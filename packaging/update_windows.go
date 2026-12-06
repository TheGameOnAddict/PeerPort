// The updater runs as a separate process so Windows can unlock the installed executable.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"
	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

const (
	releaseBase   = "https://github.com/TheGameOnAddict/PeerPort/releases"
	latestAPI     = "https://api.github.com/repos/TheGameOnAddict/PeerPort/releases/latest"
	installerKey  = `Software\Microsoft\Windows\CurrentVersion\Uninstall\{FCC25325-B79C-4182-BA43-35EE804028A5}_is1`
	maxUpdateSize = 128 << 20
)

var stableVersion = regexp.MustCompile(`^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$`)

type releaseAsset struct {
	Name   string `json:"name"`
	Digest string `json:"digest"`
	URL    string `json:"browser_download_url"`
	Size   int64  `json:"size"`
}

type githubRelease struct {
	Tag        string         `json:"tag_name"`
	Draft      bool           `json:"draft"`
	Prerelease bool           `json:"prerelease"`
	Assets     []releaseAsset `json:"assets"`
}

func newerVersion(candidate, installed string) bool {
	if !stableVersion.MatchString(candidate) || !stableVersion.MatchString(installed) {
		return false
	}
	current := strings.Split(installed, ".")
	for i, field := range strings.Split(candidate, ".") {
		a, _ := strconv.Atoi(field)
		b, _ := strconv.Atoi(current[i])
		if a != b {
			return a > b
		}
	}
	return false
}

func updateClient() *http.Client {
	return &http.Client{
		Timeout: 5 * time.Minute,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if len(via) >= 5 || req.URL.Scheme != "https" || req.URL.User != nil || req.URL.Port() != "" {
				return errors.New("untrusted update redirect")
			}
			switch req.URL.Hostname() {
			case "github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com":
				return nil
			default:
				return errors.New("untrusted update host")
			}
		},
	}
}

func selectUpdate(release githubRelease, candidate, installed string, installer bool) (releaseAsset, error) {
	if !newerVersion(candidate, installed) || release.Tag != "v"+candidate || release.Draft || release.Prerelease {
		return releaseAsset{}, errors.New("The latest stable release changed. Check for updates again.")
	}
	name := "PeerPort-" + candidate
	if installer {
		name += "-Setup"
	}
	name += ".exe"
	expectedURL := releaseBase + "/download/" + release.Tag + "/" + name
	for _, asset := range release.Assets {
		_, err := updateDigest(asset.Digest)
		if asset.Name == name && asset.URL == expectedURL && asset.Size > 0 && asset.Size <= maxUpdateSize && err == nil {
			return asset, nil
		}
	}
	return releaseAsset{}, errors.New("GitHub does not have a verified Windows download for this release.")
}

func updateDigest(value string) ([]byte, error) {
	encoded, found := strings.CutPrefix(value, "sha256:")
	digest, err := hex.DecodeString(encoded)
	if !found || err != nil || len(digest) != sha256.Size {
		return nil, errors.New("Invalid update checksum.")
	}
	return digest, nil
}

func latestUpdate(ctx context.Context, client *http.Client, candidate string, installer bool) (releaseAsset, error) {
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, latestAPI, nil)
	if err != nil {
		return releaseAsset{}, err
	}
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("User-Agent", "PeerPort")
	response, err := client.Do(req)
	if err != nil {
		return releaseAsset{}, errors.New("Couldn’t reach GitHub. Check your connection and try again.")
	}
	defer response.Body.Close()
	var release githubRelease
	if response.StatusCode != http.StatusOK ||
		json.NewDecoder(io.LimitReader(response.Body, 256<<10)).Decode(&release) != nil {
		return releaseAsset{}, errors.New("GitHub couldn’t provide the latest release. Try again later.")
	}
	return selectUpdate(release, candidate, version, installer)
}

func downloadUpdate(ctx context.Context, client *http.Client, asset releaseAsset, file *os.File) error {
	defer file.Close()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, asset.URL, nil)
	if err != nil {
		return err
	}
	response, err := client.Do(req)
	if err != nil {
		return errors.New("The update download failed. Try again.")
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return errors.New("GitHub couldn’t deliver the update. Try again later.")
	}
	hash := sha256.New()
	length, err := io.Copy(io.MultiWriter(file, hash), io.LimitReader(response.Body, asset.Size+1))
	if err != nil || length != asset.Size {
		return errors.New("The update download was incomplete or couldn’t be saved.")
	}
	expected, err := updateDigest(asset.Digest)
	if err != nil || !bytes.Equal(expected, hash.Sum(nil)) {
		return errors.New("The download failed SHA-256 verification. PeerPort did not install it.")
	}
	return file.Sync()
}

func installedBySetup(executable string) bool {
	key, err := registry.OpenKey(registry.CURRENT_USER, installerKey, registry.QUERY_VALUE)
	if err != nil {
		return false
	}
	defer key.Close()
	folder, _, err := key.GetStringValue("InstallLocation")
	return err == nil && folder != "" && strings.EqualFold(filepath.Clean(executable), filepath.Join(folder, "PeerPort.exe"))
}

func copyUpdateHelper(executable, destination string) error {
	source, err := os.Open(executable)
	if err != nil {
		return err
	}
	defer source.Close()
	target, err := os.OpenFile(destination, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	_, err = io.Copy(target, source)
	return errors.Join(err, target.Close())
}

func (desktop *Desktop) InstallUpdate(candidate string) error {
	if !desktop.updating.CompareAndSwap(false, true) {
		return errors.New("An update is already in progress.")
	}
	defer desktop.updating.Store(false)
	if !newerVersion(candidate, version) {
		return errors.New("Check for a newer release first.")
	}
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	installer := installedBySetup(executable)
	client := updateClient()
	asset, err := latestUpdate(desktop.ctx, client, candidate, installer)
	if err != nil {
		return err
	}
	root := filepath.Join(filepath.Dir(desktop.trayPreference), "Updates")
	if err := os.MkdirAll(root, 0700); err != nil {
		return err
	}
	if entries, err := os.ReadDir(root); err == nil {
		for _, entry := range entries {
			if !entry.IsDir() || !strings.HasPrefix(entry.Name(), "pending-") {
				continue
			}
			if info, err := entry.Info(); err == nil && time.Since(info.ModTime()) > 48*time.Hour {
				_ = os.RemoveAll(filepath.Join(root, entry.Name()))
			}
		}
	}
	work, err := os.MkdirTemp(root, "pending-")
	if err != nil {
		return err
	}
	launched := false
	defer func() {
		if !launched {
			_ = os.RemoveAll(work)
		}
	}()
	stageDir := work
	mode := "setup"
	if !installer {
		// Stage in the executable’s directory so the final replacement stays on one volume.
		stageDir = filepath.Dir(executable)
		mode = "portable"
	}
	file, err := os.CreateTemp(stageDir, "PeerPort-update-*.exe")
	if err != nil {
		return errors.New("PeerPort can’t save the update here. Check folder permissions or download the update from GitHub.")
	}
	defer func() {
		if !launched {
			_ = os.Remove(file.Name())
		}
	}()
	if err := downloadUpdate(desktop.ctx, client, asset, file); err != nil {
		return err
	}
	helper := filepath.Join(work, "PeerPort-updater.exe")
	if err := copyUpdateHelper(executable, helper); err != nil {
		return err
	}
	command := exec.Command(helper, "--apply-update", mode, strconv.Itoa(os.Getpid()), executable, file.Name(), asset.Digest)
	if err := command.Start(); err != nil {
		return errors.New("Windows couldn’t start the updater. PeerPort is still open.")
	}
	launched = true
	desktop.quitting.Store(true)
	runtime.Quit(desktop.ctx)
	return nil
}

func waitForUpdateParent(pid uint32) error {
	process, err := windows.OpenProcess(windows.SYNCHRONIZE, false, pid)
	if errors.Is(err, windows.ERROR_INVALID_PARAMETER) {
		return nil // The original process already exited.
	}
	if err != nil {
		return err
	}
	defer windows.CloseHandle(process)
	result, err := windows.WaitForSingleObject(process, 60_000)
	if err != nil {
		return err
	}
	if result != windows.WAIT_OBJECT_0 {
		return errors.New("PeerPort didn’t close in time to apply the update.")
	}
	return nil
}

func applyUpdate(args []string) error {
	if len(args) != 5 || (args[0] != "setup" && args[0] != "portable") {
		return errors.New("Invalid update request.")
	}
	mode, executable, staged := args[0], args[2], args[3]
	pid, err := strconv.ParseUint(args[1], 10, 32)
	if err != nil || pid == 0 || !filepath.IsAbs(executable) || !filepath.IsAbs(staged) {
		return errors.New("Invalid update paths.")
	}
	if !strings.HasPrefix(filepath.Base(staged), "PeerPort-update-") ||
		(mode == "portable" && !strings.EqualFold(filepath.Dir(executable), filepath.Dir(staged))) {
		return errors.New("Invalid update staging directory.")
	}
	defer os.Remove(staged)
	if err := waitForUpdateParent(uint32(pid)); err != nil {
		return err
	}
	if err := replaceAfterExit(mode, executable, staged, args[4]); err != nil {
		_ = exec.Command(executable).Start()
		return err
	}
	return exec.Command(executable).Start()
}

func replaceAfterExit(mode, executable, staged, checksum string) error {
	expected, err := updateDigest(checksum)
	if err != nil {
		return err
	}
	file, err := os.Open(staged)
	if err != nil {
		return err
	}
	hash, hashErr := sha256File(file)
	if err := errors.Join(hashErr, file.Close()); err != nil {
		return err
	}
	if !bytes.Equal(expected, hash) {
		return errors.New("The staged update failed SHA-256 verification.")
	}
	if mode == "setup" {
		if err := exec.Command(staged, "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR="+filepath.Dir(executable)).Run(); err != nil {
			return fmt.Errorf("The PeerPort installer didn’t finish: %w", err)
		}
		return nil
	}
	source, err := windows.UTF16PtrFromString(staged)
	if err != nil {
		return err
	}
	destination, err := windows.UTF16PtrFromString(executable)
	if err != nil {
		return err
	}
	return windows.MoveFileEx(source, destination, windows.MOVEFILE_REPLACE_EXISTING|windows.MOVEFILE_WRITE_THROUGH)
}

func sha256File(file *os.File) ([]byte, error) {
	hash := sha256.New()
	length, err := io.Copy(hash, io.LimitReader(file, maxUpdateSize+1))
	if err != nil {
		return nil, err
	}
	if length == 0 || length > maxUpdateSize {
		return nil, errors.New("Invalid update file size.")
	}
	return hash.Sum(nil), nil
}
