# ADA

A secure, native chat client for [Ollama](https://ollama.com). GTK4 and libadwaita, Wayland only, built as a Flatpak.

ADA keeps your chats and a persistent cross-chat memory in an **encrypted database** (SQLCipher). The passphrase is typed at every start and never stored. If the database file ever leaves your machine (backup, file sync, copy), it stays unreadable.

> **Status: experimental, not audited.** Please read [SECURITY.md](SECURITY.md) before you trust it with anything sensitive.

> **AI disclosure.** ADA was written with AI assistance (Anthropic's Claude and OpenAI Codex) and tested by the maintainer, who is not a professional developer. The app icon was created with an AI image tool. Independent review is very welcome.

![ADA](data/icons/io.github.AtomicForge.Ada-256.png)

## Features

- Chat with your local Ollama models, streamed live, with a stop button
- Your messages in speech bubbles, a button to copy each answer as displayed, `Ctrl+S` shows or hides the sidebar
- **Quote** part of an answer: select text, right-click, choose Quote, and your next message starts with it
- **Text size:** hold `Ctrl` and turn the mouse wheel, or `Ctrl`+`+`, `Ctrl`+`-`, `Ctrl`+`0` (saved)
- **Answer length:** Compact, Medium or Detailed
- **Images:** attach up to 4 PNG, JPEG or WebP files (5 MB each) with the paperclip button or paste them with Ctrl+V, if the model can read images; click a picture to see it bigger
- **Documents:** attach `.txt` (UTF-8), `.docx` or `.odt` files (5 MB each) with the paperclip button; only their text is saved and sent, up to 40,000 characters per message. Headers, footers, comments and the footnotes of `.docx` files are not read. PDF is not supported. Long documents may not fit into the context size of your model, which can then ignore parts without telling you
- Answers use the serif font PT Serif (included in the Flatpak; from source it must be installed, otherwise another serif font is used); Settings can switch to sans serif
- A default model for new chats can be chosen in Settings; saved chats keep their own model
- **Incognito chats:** not saved, no memory used, nothing added to the memory
- Chat list: new, rename, delete
- **Encrypted storage** for chats, titles, memory and settings
- **Profiles:** separate chats, memory and settings, each in its own encrypted database with its own passphrase. The passphrase alone opens its profile; no profile names are shown before that. Choose **New profile** on the unlock screen; the lock button locks ADA or switches profiles; Settings renames or deletes the open profile (deleting asks for its passphrase again)
- **Memory** across normal chats with an editable profile, original notes and automatic summaries
- Optional **web search** through your own SearXNG container: the local model proposes at most 2 short search terms, you check and edit them every time, and only those terms are sent, never your message
- "Find automatically" for Ollama and SearXNG on localhost
- Answers are shown with a small, safe Markdown subset (headings, bold, italic, code, lists); links, images and HTML are never interpreted
- Small codebase, one third-party dependency (`sqlcipher3`)
- English interface only

## Memory

Open **Memory** in the sidebar. Both editable tabs support **Suggest facts** from your messages in the current chat. Review the draft, then press **Save** to apply it.

With automatic updates on, ADA asks the model for lasting facts in your newest message and adds new notes. When a note should change (for example “the app xy is finished”), ADA shows the old and the new text and asks: **Replace**, **Keep both** or **Ignore**. A note is never changed without your click. **Tidy up** proposes to merge repeated notes; review the draft, then press **Save**. It compares notes in blocks of about 6,000 characters, and refuses merges that add words or lose numbers, names or a “not”. Both depend on what your model finds.

- **Base Memory** holds up to 4,000 characters about you. ADA includes the full profile in normal chat requests and keeps it out of automatic summaries. Use one field per line, such as `Location: London` or `Alter: 30`. A message like “I now live in Madrid” or “Ich wohne jetzt in Madrid” can replace the existing location. To update a custom field, try “Mein Beruf ist jetzt Arzt” for a line named `Beruf`.
- **Memory** holds the original notes. Write one fact per line, starting with `- `. With automatic updates enabled, ADA checks for 8,000 characters of active notes after completed turns and after you save changed notes. It asks your selected Ollama model to shorten older lines and keeps at least the last 1,500 characters intact. Subsequent summaries can include the previous summary. The encrypted originals stay editable up to a total of 200,000 characters.
- **Summary** shows the current shortened text. A summary can miss details. Edit the original notes to correct them, or choose **Discard summary** and **Save** to remove the shortened view. ADA can make a new one on a later turn.

Automatic updates recognize simple statements in English and German. Check the result in **Base Memory** after a change. For other wording, duplicate fields or complex entries, edit the profile directly. Turn off **Update memory automatically** in Settings to stop new automatic notes, profile changes and summaries. Existing memory is still used in normal chats. Incognito chats neither read nor update it.

ADA sends up to 20,000 characters of active ordinary notes to the chat model, plus up to three relevant older excerpts. If the model cannot produce a usable summary or a long entry has no safe boundary, newer notes take priority. You can always inspect the originals in **Memory**. The model's own context window may limit how much it reads.

## Install

ADA is not on Flathub: Flathub's policy does not allow code written with AI assistance. ADA is distributed from its own signed Flatpak repository instead. You need Flatpak with the [Flathub](https://flathub.org/setup) remote set up (the GNOME runtime comes from there).

```
flatpak install --user https://atomicforge.github.io/ada-flatpak/ada.flatpakref
flatpak run io.github.AtomicForge.Ada
```

Updates come with `flatpak update`. The repository is signed with a dedicated key, and Flatpak checks every download against it. To compare the key yourself, fetch it and look at its fingerprint:

```
curl -O https://atomicforge.github.io/ada-flatpak/ada.gpg
gpg --show-keys --fingerprint ada.gpg
```

The fingerprint must be `5E9F 29EB 55AF C45E 9403  D6E0 BCD3 8AF8 6188 E489`.

You need a running Ollama server (default `http://localhost:11434`) that supports the `:local` model suffix. For web search, enable JSON output in SearXNG by adding `json` under `search:` → `formats:` in `settings.yml`.

### Upgrading to 0.4.0

- **Back up your database first.** 0.4.0 changes its format on the first start, and older versions cannot open it afterwards. Close ADA, then copy the folder `~/.var/app/io.github.AtomicForge.Ada/data/ada/`.
- Your passphrase stays the same.

### Upgrading from 0.3.2 or older

- ADA requests local inference on the configured Ollama server. If a chat's model is missing or cloud-based, choose a local model before sending. If Ollama rejects the `:local` suffix, update Ollama. For an additional safeguard, set [`OLLAMA_NO_CLOUD=1`](https://docs.ollama.com/faq#how-do-i-disable-ollama-cloud-features) on the server and restart it.
- If you use HTTP over a private network, open **Settings** and save the addresses again. Use HTTPS where possible. ADA requires confirmation before using unencrypted HTTP outside loopback.
- Changing either service address stops the current response. Sending another message in an existing chat shares its history with the newly selected Ollama server.

The Flatpak has only three permissions: Wayland, network (to reach Ollama and SearXNG) and GPU (`dri`). Your data lives in `~/.var/app/io.github.AtomicForge.Ada/data/ada/`.

## Build from source (Flatpak)

You need Flatpak with the GNOME 51 runtime and SDK, and `org.flatpak.Builder`:

```
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51 org.flatpak.Builder
flatpak run org.flatpak.Builder --user --install --force-clean build-dir io.github.AtomicForge.Ada.yaml
flatpak run io.github.AtomicForge.Ada
```

### Publishing a signed update (maintainer only)

Review the commit and [release script](tools/publish-flatpak.sh) before running
`bash tools/publish-flatpak.sh --publish` from the checkout. This requires the
repository signing key in local GnuPG and Git push access to `AtomicForge/ada-flatpak`.
The script builds committed files from HEAD, signs locally, checks installation in a
separate Flatpak directory and pushes the repository to GitHub Pages. It prints the
working directory under your home folder so you can inspect and remove it afterwards.

## Run from source and test

You need GTK 4, libadwaita 1, PyGObject, a C compiler, Python and OpenSSL development
headers, setuptools (69 or newer) and wheel. Use a build environment without Conan
so the binding links against system OpenSSL.

```
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --no-build-isolation --no-deps --no-cache-dir --require-hashes -r requirements.txt
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m ada
```

The tests for networking, storage and rendering run without a display. For the additional GTK tests, run `GDK_BACKEND=wayland .venv/bin/python -m unittest discover -s tests/gtk` in a Wayland session with Python 3.11 or newer. These tests use temporary databases and keep network workers offline.

## Known limitations

- A forgotten passphrase cannot be recovered. This is by design.
- No passphrase change, no export, no automatic lock after inactivity.
- No PDF upload.
- With web search on, the short search terms you confirm are sent to your SearXNG, which forwards them to its search engines, and the engines see your home IP address. Check the terms for personal details before you confirm. The proposal is an extra model call, so the answer starts later. ADA does not show the source URLs under the answer yet.
- Models can cut an answer when their context window is small. There is no context-size setting yet.
- Python cannot reliably wipe the passphrase or chat text from memory, so incognito chats are not protected against memory forensics.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).

ADA uses [sqlcipher3](https://github.com/coleifer/sqlcipher3) (zlib license) and [SQLCipher](https://www.zetetic.net/sqlcipher/) by Zetetic (BSD-style license). See [Supply chain](SECURITY.md#supply-chain) for the source checks and what the app includes.
