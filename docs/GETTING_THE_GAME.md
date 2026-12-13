# Getting the game files

This repo has no game files. Download the Battlefield Heroes client (1.126.254667.0) with
[Battlefield-Heroes-Downloader](https://github.com/heartboundforthefloor/Battlefield-Heroes-Downloader), which fetches it from EA's patch CDN and checks it against a SHA-256 list.

## 1. Download and install

Run `BFHInstaller.exe` (built by the downloader's `build_exe.py`), or from source:

```
git clone https://github.com/heartboundforthefloor/Battlefield-Heroes-Downloader
cd Battlefield-Heroes-Downloader
python bfhinstaller.py
```

Pick an install folder (default `C:\Games\Battlefield Heroes`) and tick **Verify installed files with SHA-256**.

Without a window:

```
python bfhinstaller.py --install-dir "C:\Games\Battlefield Heroes" --cache-dir C:\bfh_cache --verify
```

`--cache-dir` keeps the downloaded archives, so a second install (for example a separate copy for the server) can use `--offline` and download nothing.

## 2. Copy the server scripts into the install

```
xcopy /E /Y server_python "C:\Games\Battlefield Heroes\python\"
xcopy /E /Y server_mods   "C:\Games\Battlefield Heroes\mods\"
```

Then `set BFH_EXE=C:\Games\Battlefield Heroes\BFHeroes.exe` and follow the Quick start in the main README.

## Linux

Run the downloader the same way (`python3 bfhinstaller.py --install-dir ~/bfh/install --verify`), then
copy `server_python/` and `server_mods/` into it. `linux/bfhenv.sh` points `BFH_EXE` at `~/bfh/install/BFHeroes.exe`.

The stock `BFHeroes.exe` is all you need: `dedi_crash.py` and `join_client.py` turn blazeSockets off in memory when they start the game.
