# Packaging Orca-Accessible-Wrapper

Everything here turns the source tree into the program users install.
Build machine only; users need none of it.

The build runs on Windows. With mise (see `mise.toml`), from an elevated
terminal the first time:

    mise run bootstrap
    mise run build

Without it, install Inno Setup 6 and then:

    pip install pyinstaller pywebview cascadio
    python packaging\build.py            bundle + installer
    python packaging\build.py --bundle   the PyInstaller bundle only
    python packaging\build.py --unsigned ignore signing.json this time

- `Orca-Accessible-Wrapper.spec` - the PyInstaller recipe (one folder, the
  static files as data, the 3MF engine as a bundled module, the version
  resource). It makes two programs: `Orca-Accessible-Wrapper.exe` has its
  own window, `Orca-Accessible-Wrapper-Server.exe` a console for server
  mode.
- `Orca-Accessible-Wrapper.iss` - the Inno Setup script (per-user install, WebView2
  check, shortcuts, uninstaller, optional signing).
- `build.py` - runs both, in order, and signs when configured.
- `make_icon.py` - draws `orca-accessible-wrapper.ico` from the CSS logo mark.
- `signing.example.json` - the shape of the local signing
  configuration.

Outputs (git-ignored): `build\` (PyInstaller's work folder and the
version resource), `dist\Orca-Accessible-Wrapper\` (the bundle), `output\`
(`Orca-Accessible-Wrapper-Setup-<version>.exe`). The version number is
`app\version.py`.

After a build, the suite drives the built program itself:

    mise run test:packaged

## Checking a build by hand

What the tests cannot see. Nobody has done this for this fork yet:

- Install it, start it from the Start menu, and read the first page with
  a screen reader.
- Go through setup: OrcaSlicer is found by itself, each Browse button
  opens a dialog, and focus returns to the field.
- On the Start page and under Placement, the file button opens a dialog
  that takes several files, and the screen reader says which were chosen
  and how the upload went.
- Add a printer, build a project from an STL and from a STEP file, and
  slice it. No black console window may appear.
- Press Download the G-code in the window: Windows asks where to save it,
  and the file is there afterwards.
- Close the window: no Orca-Accessible-Wrapper process stays behind.
- Run `Orca-Accessible-Wrapper-Server.exe --host 0.0.0.0`, allow it in the
  Windows firewall, and open the address it prints from another machine.
- Uninstall it: the projects folder and the settings stay.

## Making a release

1. Change the version in `app/version.py`, in a pull request, and merge it.
2. Tag that commit on `main` and push the tag, here for version 0.1.0:

       git tag v0.1.0
       git push origin v0.1.0

3. GitHub checks that the tag is the version, runs the tests, builds the
   installer and makes a **draft** release with the installer and its
   checksum (`.github/workflows/release.yml`). It takes about ten minutes.
4. Open the draft on the releases page. Install that installer, go through
   the list above, write what is new, and publish.

If something is wrong, delete the draft and the tag, fix it on `main` and
start again. Once a version is published, give the next one a new number.

The text of the draft is `release-notes.md`. The versions 1.0.0 to 1.4.1
cannot be used: AccessSlice's tags for them are in this repository.

## Code signing

Signing attaches a certificate to both programs, the installer and the
uninstaller, so Windows can show who built them and that they were
not altered. It needs signtool from the Windows SDK (found
automatically) and a certificate. The build signs when
`packaging\signing.json` exists:

    {"sign_args": ["/sha1", "<thumbprint>"],
     "timestamp": "http://timestamp.digicert.com"}

`sign_args` is whatever selects your certificate for signtool;
`timestamp` is an RFC 3161 server (the signature stays valid after the
certificate expires). The file is git-ignored - never commit it, and
never put a .pfx password in it. Every file is signed with a SHA-256
digest and timestamped; `signtool verify /pa /v` is printed after each.

### Where a certificate comes from

- **SignPath Foundation** (free, open-source projects): they sign the
  release artefacts on their service after the repository is public.
  No local `signing.json`; follow their onboarding instead.
- **Azure Trusted Signing** (Microsoft, monthly fee, no hardware):
  install their signtool library, then
  `"sign_args": ["/dlib", "<Azure.CodeSigning.Dlib.dll>", "/dmdf", "<metadata.json>"]`
  with the Azure login done in the same shell.
- **A certificate on a USB token, smart card, or imported into the user
  store** (Certum, DigiCert, Sectigo, GlobalSign, SSL.com, ...):
  `"sign_args": ["/sha1", "<thumbprint>"]`. The token's own PIN dialog
  appears at each signing.

### Trying the mechanics without a real certificate

A self-signed certificate proves the pipeline end to end - Windows
still says "Unknown publisher", because nobody vouches for it:

    $c = New-SelfSignedCertificate -Type CodeSigningCert `
         -Subject "CN=Orca-Accessible-Wrapper test signing" `
         -CertStoreLocation Cert:\CurrentUser\My
    $c.Thumbprint

Put that thumbprint in `signing.json`, build, then check with
`Get-AuthenticodeSignature` on the outputs. Remove the certificate
from `Cert:\CurrentUser\My` and delete `signing.json` afterwards.
