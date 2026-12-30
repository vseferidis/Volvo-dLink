# Volvo-dLink

Write an app for a Volvo Sensus head unit on your Mac, save, and install it in the car over Wi-Fi. No GitHub round trip and no USB stick for each build. The app's log comes back to your terminal.

**Tested and working in a real car with an IHU 3.2**: apps install over Wi-Fi in seconds, without a restart.

> [!CAUTION]
> Install and test only while parked. This is unofficial software and you use it at your own risk: a faulty app can upset the head unit. The IHU 3.0 and 3.1 have not been tried. Not affiliated with Volvo.

## Set up, once

You need a Mac with [uv](https://docs.astral.sh/uv/) (`brew install uv`) and Apple's command line tools, and a car with [Homebrew](https://github.com/aaayd/SPAppstore).

1. On the Mac, make Dev Link, the app that receives your builds:

   ```sh
   ./sensus link
   ```

2. Copy the `.vbf` it names into a **folder** on a FAT32 USB stick, not to the top level.
3. In the car: **Homebrew > Repositories > Install from USB**, and choose the file.

## Every day

1. Put the car and the Mac in the same Wi-Fi. A phone's hotspot works if it lets its devices talk to each other.
2. On the Mac:

   ```sh
   ./sensus dev hello-volvo
   ```

3. Open **Dev Link** in the car. If it does not find the Mac, tap **Mac's address** and type the one that `sensus dev` shows.
4. When the terminal says *Installed*, open the app in the car.
5. Edit `apps/hello-volvo/qml/main.qml` and save, then open **Dev Link** again: it takes the new build and sends the app's log.

If macOS asks whether Python may accept incoming connections, allow it.

| Command | Does |
|---|---|
| `./sensus new "My App"` | makes a new app in `apps/my-app` |
| `./sensus preview my-app` | shows its page in a window, no car needed; H changes between tile and full screen |
| `./sensus dev my-app` | offers it to the car on every save and shows its log |
| `./sensus push my-app` | sends it once |
| `./sensus send PACKAGE` | sends a finished package made elsewhere: a folder, `.zip` or `.vbf`. Its log comes back only if it is in `data\view.log` |
| `./sensus usb my-app` | makes a file for a USB stick instead |
| `./sensus test` | runs all tests against the emulated car |

## Writing an app

- An app is a page in QML: `qml/main.qml`. The car has **Qt 5.1**, so use only `import QtQuick 2.0`, and no `let`, `const` or arrow functions. `sensus` finds these before the car does.
- `console.log(...)` shows in your terminal.
- For C code, put `.c` files in the app's `src/` folder and see [`host/app.h`](host/app.h). Dev Link itself is made that way.
- Never change an app's `PackageID` in `app.conf`, and never use another app's.

## Safety

- The Mac and its Dev Link share a secret, made by `./sensus link` and kept in `.secret/`. Every message is signed with it, so nobody else in the Wi-Fi can install anything or change a build on its way.
- The messages are **signed, not encrypted**: others in the same Wi-Fi can read your builds and logs.
- The Dev Link `.vbf` contains the secret. **Do not publish it.** Git ignores it here.
- Dev Link works only while it is open. It has no background program, and it refuses to replace Homebrew, itself, or an app with another name.

## What a car has shown

Seen in one car with an IHU 3.2, on 30 December 2026:

- Dev Link reached the Mac over the home Wi-Fi. The unit's firewall let it through.
- The unit's app manager took new apps of 23 kB and 656 kB. Each was installed about a second after it was sent, without a restart.
- A new build went in over an older one in three seconds.
- **Dev Link stops answering when another app is opened.** Open it again for the next build. It connects by itself and sends the log that is missing.

Not seen in a car yet: a phone's hotspot, and an IHU 3.0 or 3.1.

When something fails, Dev Link's screen says what, with the unit's error number. Its log is in `\HDD3\Qt\0x000000E8\data\view.log`, and is copied to a USB stick that is plugged in while it is open.

## How it is made

| | |
|---|---|
| `sensus.py`, `tools/` | the Mac's side |
| `devlink/` | the car's side; [`src/wire.h`](devlink/src/wire.h) and [`src/link.c`](devlink/src/link.c) describe the messages |
| `host/` | the view program that every app here shares |
| `template/` | what `./sensus new` starts from |
| `tests/` | the emulated car and the tests |

## Built on

- [OpenIHU SDK](https://github.com/x119/OpenIHU) by X119 and the OpenIHU community (MIT): the toolchain, the view program and the firewall code
- [sensus-sdk](https://github.com/sls13n/sensus-sdk) by Saki (sls13n), on which that builds
- [vbf-usb-pack](https://github.com/madboydwg/vbf-usb-pack) by madboydwg (MIT): the USB file format
- [SPAppstore (Homebrew)](https://github.com/aaayd/SPAppstore) by aaayd: its documentation of the unit's app manager. None of its code is used
- [BearSSL](https://bearssl.org) by Thomas Pornin (MIT)

[MIT](LICENSE)
