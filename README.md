# Desktop Pet

An animated pet that lives on your Windows desktop: it walks, sits, sleeps, plays
and reminds you to take a break.

## Download

1. Open [the latest release](../../releases/latest) and download `DesktopPet.exe`.
2. Put it in a folder you own, for example `Documents\DesktopPet`.
3. Run it. Right-click your pet to open the settings.

The exe is not code-signed, so Windows SmartScreen may warn on the first run.
Choose **More info > Run anyway**.

## Features

- **Pets:** cat, dog, panda, fox, tiger, rabbit, parrot, owl, goldfish and web hero,
  each in several colours
- **Control center:** futuristic settings window with neon, dark and light themes
- **Reminders:** rest breaks and drinking water
- **Computer warnings:** the pet can panic when CPU or disk usage is high
  (off by default)
- **Taskbar aware:** the pet moves out of the way of an auto-hidden taskbar
- **Low-power mode:** for slower computers
- **Automatic updates:** new releases install themselves

Settings and the error log are stored in `%APPDATA%\DesktopCat`.

## For the developer

### Publish a release

Open **Actions > Release > Run workflow** and enter a version number. Start with
`12.0.0`, and use a higher number each time (`12.0.1`, `12.1.0`). Running pets pick
up the update within six hours, or at their next start.

The repository must be **public**, because the app cannot read releases from a
private one. The workflow writes the repository name into the exe.

Anyone who can push to this repository can send code to every user, so turn on
two-factor login for your GitHub account.

### Build on your own PC

```powershell
.\build.ps1 -Repo yourname/desktop-pet -Version 12.0.0
```

Without `-Repo` the exe works normally but does not update itself.

| File | What it does |
| --- | --- |
| `main.py` | The app: behaviour and settings window |
| `realistic.py` | Draws the animals |
| `sprites.py` | Shows the animals on the desktop |
| `updater.py` | Downloads and installs new releases |
| `make_logos.py` | Makes `logos.py` and `app.ico` |
| `build.ps1`, `DesktopPet.spec` | Build the exe |
| `.github/workflows/release.yml` | Builds and publishes a release on GitHub |
