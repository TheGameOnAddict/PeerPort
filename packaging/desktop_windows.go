// PeerPort's Windows window hosts the local dashboard in Microsoft WebView2.
package main

import (
	"bufio"
	"bytes"
	"context"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
	"unsafe"

	"github.com/getlantern/systray"
	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/options/windows"
	"github.com/wailsapp/wails/v2/pkg/runtime"
)

var version string
var getAsyncKeyState = syscall.NewLazyDLL("user32.dll").NewProc("GetAsyncKeyState")

//go:embed PeerPort.ico
var trayIcon []byte

type Desktop struct {
	ctx            context.Context
	trayReady      atomic.Bool
	updating       atomic.Bool
	quitting       atomic.Bool
	closeToTray    atomic.Bool
	trayPreference string
	preferenceLock sync.Mutex
}

func (desktop *Desktop) CloseToTrayEnabled() bool {
	return desktop.closeToTray.Load()
}

func (desktop *Desktop) SetCloseToTray(enabled bool) error {
	desktop.preferenceLock.Lock()
	defer desktop.preferenceLock.Unlock()
	if enabled {
		if err := os.MkdirAll(filepath.Dir(desktop.trayPreference), 0700); err != nil {
			return err
		}
		file, err := os.OpenFile(desktop.trayPreference, os.O_CREATE|os.O_WRONLY, 0600)
		if err != nil {
			return err
		}
		if err := file.Close(); err != nil {
			return err
		}
	} else if err := os.Remove(desktop.trayPreference); err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	desktop.closeToTray.Store(enabled)
	return nil
}

func (desktop *Desktop) beforeClose(ctx context.Context) bool {
	if desktop.quitting.Load() || !desktop.closeToTray.Load() || !desktop.trayReady.Load() {
		return false
	}
	const vkShift = 0x10
	state, _, _ := getAsyncKeyState.Call(vkShift)
	if state&0x8000 != 0 {
		return false
	}
	runtime.WindowHide(ctx)
	return true
}

func (desktop *Desktop) startTray(stop <-chan struct{}) {
	goruntime.LockOSThread()
	defer goruntime.UnlockOSThread()
	systray.Run(func() {
		systray.SetIcon(trayIcon)
		systray.SetTooltip("PeerPort")
		open := systray.AddMenuItem("Open PeerPort", "Show the PeerPort window")
		quit := systray.AddMenuItem("Quit PeerPort", "Stop transfers and exit PeerPort")
		desktop.trayReady.Store(true)
		defer desktop.trayReady.Store(false)
		for {
			select {
			case <-open.ClickedCh:
				runtime.WindowUnminimise(desktop.ctx)
				runtime.WindowShow(desktop.ctx)
			case <-quit.ClickedCh:
				desktop.quitting.Store(true)
				runtime.Quit(desktop.ctx)
			case <-stop:
				systray.Quit()
				return
			}
		}
	}, nil)
}

func (desktop *Desktop) ChooseShareFiles() ([]string, error) {
	return runtime.OpenMultipleFilesDialog(desktop.ctx, runtime.OpenDialogOptions{Title: "Choose files to share"})
}

func (desktop *Desktop) ChooseSaveFile(suggested string) (string, error) {
	return runtime.SaveFileDialog(desktop.ctx, runtime.SaveDialogOptions{
		Title: "Save received file", DefaultFilename: suggested,
		CanCreateDirectories: true,
	})
}

func showStartupError(err error) {
	title, _ := syscall.UTF16PtrFromString("PeerPort")
	message, _ := syscall.UTF16PtrFromString(err.Error())
	user32 := syscall.NewLazyDLL("user32.dll")
	user32.NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(title)), 0x10)
}

func startDesktop(runtimeDir, folder string) error {
	app := pythonCommand(runtimeDir, folder,
		"--desktop", "--no-open", "--dashboard-port", "0")
	app.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	input, err := app.StdinPipe()
	if err != nil {
		return err
	}
	defer input.Close()
	output, err := app.StdoutPipe()
	if err != nil {
		return err
	}
	var diagnostics bytes.Buffer
	app.Stderr = &diagnostics
	if err := app.Start(); err != nil {
		return err
	}
	stream := bufio.NewReader(output)
	line, err := stream.ReadString('\n')
	if err != nil {
		input.Close()
		app.Wait()
		message := strings.TrimSpace(diagnostics.String())
		if message == "" {
			message = "PeerPort could not start its local server."
		}
		return errors.New(message)
	}

	done := make(chan struct{})
	go func() {
		io.Copy(io.Discard, stream)
		app.Wait()
		close(done)
	}()
	defer func() {
		input.Close()
		select {
		case <-done:
		case <-time.After(20 * time.Second):
			app.Process.Kill()
			<-done
		}
	}()

	address, err := url.Parse(strings.TrimSpace(strings.TrimPrefix(line, "PeerPort dashboard: ")))
	if err != nil || address.Scheme != "http" || address.Hostname() != "127.0.0.1" {
		return errors.New("PeerPort returned an invalid local dashboard address.")
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return err
	}
	desktop := &Desktop{trayPreference: filepath.Join(cache, "PeerPort", "close-to-tray")}
	info, err := os.Stat(desktop.trayPreference)
	desktop.closeToTray.Store(err == nil && info.Mode().IsRegular())
	stopTray := make(chan struct{})
	defer close(stopTray)
	return wails.Run(&options.App{
		Title: "PeerPort " + version, Width: 1190, Height: 810, MinWidth: 540, MinHeight: 420,
		BackgroundColour: options.NewRGB(247, 248, 252),
		AssetServer:      &assetserver.Options{Handler: dashboardProxy(address)},
		DragAndDrop:      &options.DragAndDrop{EnableFileDrop: true},
		Windows:          &windows.Options{WebviewUserDataPath: filepath.Join(cache, "PeerPort", "WebView2")},
		Bind:             []interface{}{desktop},
		OnBeforeClose:    desktop.beforeClose,
		OnStartup: func(ctx context.Context) {
			desktop.ctx = ctx
			go desktop.startTray(stopTray)
		},
	})
}

func dashboardProxy(address *url.URL) http.Handler {
	proxy := httputil.NewSingleHostReverseProxy(address)
	direct := proxy.Director
	proxy.Director = func(request *http.Request) {
		direct(request)
		request.Host = address.Host
	}
	return http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		// WebView2 can pass a request through without a known content length.
		// Buffer only the dashboard's small control requests or bounded disk chunks.
		if request.Method == http.MethodPost || request.Method == http.MethodPut {
			var max int64 = 256 * 1024
			if request.Method == http.MethodPut && strings.HasPrefix(request.URL.Path, "/api/peer-download/block/") {
				max = 1024 * 1024
			}
			if request.Body == nil {
				http.Error(writer, "The request is empty.", http.StatusBadRequest)
				return
			}
			data, err := io.ReadAll(http.MaxBytesReader(writer, request.Body, max))
			request.Body.Close()
			if err != nil {
				http.Error(writer, "PeerPort could not read the request.", http.StatusBadRequest)
				return
			}
			request.Body = io.NopCloser(bytes.NewReader(data))
			request.ContentLength = int64(len(data))
			request.TransferEncoding = nil
			request.Header.Set("Content-Length", fmt.Sprint(len(data)))
		}
		proxy.ServeHTTP(writer, request)
	})
}
