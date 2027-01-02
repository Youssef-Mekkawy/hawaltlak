# Hawaltlak (حوّلتلك)

Reads InstaPay transfer screenshots and turns them into a sorted, searchable list.
Everything runs on your own PC. No AI services, no cloud, no account.

> Independent project. Not affiliated with InstaPay.

## What works

- Add pictures, folders or PDFs (one screenshot per page). Repeats are found and skipped.
- Unclear values are never guessed: the app shows the picture and asks.
- Home page with search, filters, totals, a table and charts. Chats page with each person's transfers.
- One person can have several accounts. The app suggests which ones belong together.
- PDF export (sorted, original quality) and Excel export of exactly what is filtered.
- Private numbers are hidden on the page, in exports and inside the pictures, until you press Show.
- Deleted transfers can be brought back.
- "My accounts": add your own accounts once, and the app shows what you paid and what you received.
- Everything saved is encrypted (AES-256). Optional PIN when opening.
- Automatic daily backup that removes old copies, and restoring from the page.
- Arabic and English, light and dark.

Opens in its own window on Windows, Linux and Mac.

## Download

Get the newest version from this project's **Releases** page. You need neither Python nor Tesseract.

| System | File | How |
|---|---|---|
| Windows 10 and 11 | `...-windows-setup.exe` (recommended) | Double-click, choose a folder, install |
| Windows, without installing | `...-windows-portable.zip` | Right-click the zip > Properties > **Unblock** > OK. Then extract it anywhere and open `Hawaltlak.exe` |
| Mac, M1 or newer | `...-mac-arm64.dmg` | Open it and drag the app to Applications |
| Older Mac (Intel) | No file yet | [Run it from the source](#run-from-the-source) |
| Debian, Ubuntu, Mint | `...-linux-x64.deb` | Double-click, or `sudo apt install ./file.deb` |
| Other Linux | `...-linux-x64.tar.gz` | Extract it and run `Hawaltlak` |

The files are not signed yet, so Windows shows "Windows protected your PC": press *More info*, then *Run anyway*.
Only do this for files from this project's own Releases page.

Your data is not inside the app's folder, so updating or uninstalling never deletes it. See [Your data](#your-data).

## Run from the source

1. Install Python 3.10 or newer and [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) in its default folder.
2. In this folder, run (Windows):

```
python -m venv .venv
.venv\Scripts\activate
pip install -e .
python tools\get_languages.py
```

## Use

```
hawaltlak
```

The app opens in its own window. `hawaltlak-app` does the same without the black console window.
`hawaltlak --browser` opens it in your browser instead, at http://127.0.0.1:8321.

To only read files into an Excel list, without saving anything in the app:

```
hawaltlak "C:\path\to\screenshots"
```

It uses all processor cores. To keep the PC free for other work, add `--workers 2`.
That Excel list contains full account numbers, so share it with care.

## Your data

Everything is in `%LOCALAPPDATA%\Hawaltlak`: the database, a copy of each picture, and the daily backups.
Your original files are never changed. The app answers only this PC and never contacts the internet.
To move the data somewhere else, set `HAWALTLAK_HOME`.

Forgot the PIN? Enter the backup password on the lock page. There is no other way.

## Security

| What | How |
|---|---|
| Database | SQLCipher, AES-256 for the whole file |
| Pictures | AES-256-GCM, so a changed file is noticed. File names say nothing |
| Key | Random, 256 bits, locked by Windows for your account (DPAPI). On other systems: a file only your user can read |
| Restoring | A backup is tried in memory first. If anything in it is not what the app writes, it is refused and your data stays as it was |
| Backups | The same encryption. The key inside is locked with your backup password (scrypt) |
| Strong lock | Optional. The app keeps no key on the PC, and only your password opens it. Changing the program does not help |
| Wrong tries | 5, then a wait of 5, 10, 30 and 60 minutes. Saved, so a restart does not reset it |
| PIN | Optional, 6 to 8 digits. It opens the key too, so changing the program does not skip it. If a Windows PC has a security chip (TPM 2.0), the chip checks the PIN and counts wrong ones itself. Easy PINs such as 123456 or a birthday are refused |
| Opening files | Real type, size, pages and pixels are checked. A separate process with fewer rights and no key opens each file, with a time and memory limit. Its answers are checked too |
| Window | The desktop window has a secret token, new on every start. Browsers and other programs are refused |
| Page | Answers this PC only, refuses other websites, loads nothing from the internet |

**Set a backup password** (Settings) and keep it on paper. Without it, backups open only with the key on this
PC, and nobody can recover them if the PC or the Windows account is lost.

How far the separate process is limited depends on the system. On Windows it cannot change your files or read the
app's data folder, but it can still read your other files. On Linux and Mac it cannot write files. `hawaltlak --check`
shows whether the limits work on your PC.

With `--browser` there is no window token, so set a PIN if other people use the same PC.

What this does not protect against:

- On a PC without a security chip: an expert who uses your account and has time to guess the PIN. Use the strong lock there.
- A virus that is running while the app is open.
- PDF and Excel files you export. They are normal files, so share and store them with care.
- Your original screenshots, wherever you keep them.
- Data from before encryption was added is encrypted and the readable copies are deleted, but a deleted file
  can sometimes be recovered from a disk. BitLocker covers this.

Please report security problems privately to the author, not in a public issue.

## How it reads a picture

1. OCR reads the page once to find where everything is.
2. The amount, reference, date and accounts are cut out and read again several times.
3. The shape of each digit is checked without OCR, which separates 5 from 9 and 1 from 7.
4. IBANs must pass their built-in check.
5. If anything disagrees, the payment is marked "needs checking".

Only the first 4 and last 4 digits of a card are saved. The full number is only in the picture itself.

## Building the installable app

```
pip install -e ".[build]"
python packaging/build.py
```

This makes a zip and a setup file on Windows (the setup file needs [Inno Setup](https://jrsoftware.org/isdl.php)), a `.dmg` on a
Mac, and a `.deb` and `.tar.gz` on Linux. People who install it need neither Python nor Tesseract. Each system can only build its own app, so
`.github/workflows/build.yml` builds all of them on GitHub: Actions > Build the apps > Run workflow.
The exact library versions of a release are in `packaging/requirements.lock`, and its first lines say how to update them.
To publish: set the version in `pyproject.toml` and `hawaltlak/__init__.py`, then push a tag such as `v0.1.0`. GitHub builds
the files and puts them in a draft release, with their SHA-256 sums. Test them, then press Publish.

## Known limits

- Card transfers, transfers to an `@instapay` address and failed payments are only tested with made-up pictures.
- "Successful" means the screenshot says so. It does not prove that the money arrived.
- Names are for display only and may contain small mistakes. Accounts identify people.

## Tests

```
pip install -e ".[dev]"
pytest
```

Tests use made-up pictures only. **Never commit real screenshots.** Git ignores all pictures, PDFs, spreadsheets and databases
here. Also turn on the check that stops such a commit, once after cloning:

```
git config core.hooksPath tools/hooks
```

## For developers

| Folder | What it has |
|---|---|
| `hawaltlak/reader` | Reads one screenshot. `rules.py` has no images, so start there |
| `hawaltlak/store.py` | Encrypted SQLite database, people and repeats |
| `hawaltlak/vault.py`, `chip.py` | The key, the encryption and the security chip |
| `hawaltlak/backups.py`, `lock.py` | Backups and the PIN |
| `hawaltlak/server.py` | The local site |
| `hawaltlak/web` | The page, without a build step for JavaScript |
| `hawaltlak/guard.py`, `worker.py` | Opening files in the separate process |
| `hawaltlak/desktop.py` | The window |
| `packaging` | Building the installable apps |
| `design` | Source of the styles. After changing classes: `npm install`, then `npm run css` |

## License

[MIT](LICENSE), copyright 2026 Youssef Gamal Mohamed. The app contains other open-source projects with their own licenses. See [THIRD-PARTY.md](THIRD-PARTY.md).
