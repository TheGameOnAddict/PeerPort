// The Windows launcher ships PeerPort and the official Python runtime in one executable.
package main

import (
	"archive/zip"
	"bytes"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
)

//go:embed peerport-runtime.zip
var payload []byte

func run(arguments []string) (int, error) {
	if len(arguments) > 0 && arguments[0] == "--apply-update" {
		if err := applyUpdate(arguments[1:]); err != nil {
			showStartupError(err)
			return 1, err
		}
		return 0, nil
	}
	bundle, err := zip.NewReader(bytes.NewReader(payload), int64(len(payload)))
	if err != nil {
		return 1, err
	}
	if len(arguments) == 1 && arguments[0] == "--licenses" {
		for _, name := range []string{"PeerPort-LICENSE.txt", "LICENSE.txt", "GO-LICENSE.txt", "WAILS-LICENSE.txt", "WEBVIEW2-LICENSE.txt", "SYSTRAY-LICENSE.txt",
			"docs/tor.txt", "docs/libevent.txt", "docs/openssl.txt", "docs/zlib.txt", "docs/GPL-3.txt", "docs/tor-source.txt"} {
			license, err := bundle.Open(name)
			if err != nil {
				return 1, err
			}
			fmt.Printf("\n--- %s ---\n", name)
			_, copyErr := io.Copy(os.Stdout, license)
			if err := errors.Join(copyErr, license.Close()); err != nil {
				return 1, err
			}
		}
		return 0, nil
	}

	folder, err := os.MkdirTemp("", "PeerPort-")
	if err != nil {
		return 1, err
	}
	defer os.RemoveAll(folder)

	for _, entry := range bundle.File {
		if strings.HasPrefix(entry.Name, "app/") {
			if err := extract(folder, entry); err != nil {
				return 1, err
			}
		}
	}
	runtimeDir, err := installRuntime(bundle)
	if err != nil {
		return 1, err
	}

	if len(arguments) == 0 {
		if err := startDesktop(runtimeDir, folder); err != nil {
			return 1, err
		}
		return 0, nil
	}

	// Both processes receive Ctrl+C through the shared console. Wait for Python
	// to close its listeners before the temporary application files are removed.
	interrupts := make(chan os.Signal, 1)
	signal.Notify(interrupts, os.Interrupt)
	defer signal.Stop(interrupts)

	app := pythonCommand(runtimeDir, folder, arguments...)
	app.Stdin = os.Stdin
	app.Stdout = os.Stdout
	app.Stderr = os.Stderr
	if err := app.Run(); err != nil {
		var exit *exec.ExitError
		if errors.As(err, &exit) {
			return exit.ExitCode(), nil
		}
		return 1, err
	}
	return 0, nil
}

func pythonCommand(runtimeDir, folder string, arguments ...string) *exec.Cmd {
	const bootstrap = "import os, runpy, sys; sys.argv.pop(0); sys.path.insert(0, os.path.dirname(sys.argv[0])); runpy.run_path(sys.argv[0], run_name='__main__')"
	args := append([]string{"-c", bootstrap, filepath.Join(folder, "app", "peerport.py")}, arguments...)
	return exec.Command(filepath.Join(runtimeDir, "python.exe"), args...)
}

func installRuntime(bundle *zip.Reader) (string, error) {
	id, err := bundle.Open("runtime-id")
	if err != nil {
		return "", err
	}
	version, err := io.ReadAll(io.LimitReader(id, 17))
	id.Close()
	if err != nil || len(version) != 16 {
		return "", errors.New("invalid bundled runtime")
	}
	for _, char := range version {
		if !strings.ContainsRune("0123456789abcdef", rune(char)) {
			return "", errors.New("invalid bundled runtime")
		}
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return "", err
	}
	root := filepath.Join(cache, "PeerPort", "Runtime")
	folder := filepath.Join(root, string(version))
	// A stable executable path lets Windows Firewall remember a decision across launches.
	ready := func() bool {
		_, err := os.Stat(filepath.Join(folder, "python.exe"))
		return err == nil
	}
	if ready() {
		return folder, nil
	}
	if err := os.MkdirAll(root, 0700); err != nil {
		return "", err
	}
	stage, err := os.MkdirTemp(root, "install-")
	if err != nil {
		return "", err
	}
	defer os.RemoveAll(stage)
	for _, entry := range bundle.File {
		if entry.Name != "runtime-id" && !strings.HasPrefix(entry.Name, "app/") {
			if err := extract(stage, entry); err != nil {
				return "", err
			}
		}
	}
	if err := os.Rename(stage, folder); err != nil && !ready() {
		return "", err
	}
	return folder, nil
}

func extract(folder string, entry *zip.File) error {
	local, err := filepath.Localize(entry.Name)
	if err != nil {
		return err
	}
	output := filepath.Join(folder, local)
	if entry.FileInfo().IsDir() {
		return os.MkdirAll(output, 0700)
	}
	if err := os.MkdirAll(filepath.Dir(output), 0700); err != nil {
		return err
	}
	reader, err := entry.Open()
	if err != nil {
		return err
	}
	defer reader.Close()
	file, err := os.OpenFile(output, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	_, copyErr := io.Copy(file, reader)
	return errors.Join(copyErr, file.Close())
}

func main() {
	code, err := run(os.Args[1:])
	if err != nil {
		fmt.Fprintln(os.Stderr, "PeerPort could not start:", err)
		if len(os.Args) == 1 {
			showStartupError(err)
		}
	}
	os.Exit(code)
}
