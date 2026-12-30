# Security

**ADA is experimental and has not been audited.** It was written with AI assistance and tested by its maintainer. Treat it accordingly.

## What ADA protects

Chats, messages, chat titles, the memory text and settings stay **unreadable when the database file leaves your machine**, for example through backups, file sync or copying the file.

- Each profile is one separate SQLCipher 4 database with the SQLCipher defaults for key derivation and cipher. ADA never lowers them.
- The key is derived from a **passphrase that you type at every start** (at least 12 characters). It is not stored in a file, in the keyring or in settings. A wrong passphrase gives one generic error.
- The passphrase selects the profile: ADA tries it on each database. Profile names are stored only inside the encrypted database, file names are `ada.db` or random. A passphrase that already opens a profile cannot be used for a new one.
- Only the open profile can be deleted, after its passphrase is entered again. Its database file is removed; this is no secure erase, but the content stays encrypted. Backups are not touched.
- The lock button closes the database and replaces the ADA process, so no passphrase, chat text or background request of one profile is carried into the next.
- ADA refuses to run without SQLCipher. It never falls back to plain SQLite.
- Temporary data stays in memory (`temp_store = MEMORY`), deleted data is overwritten (`secure_delete = ON`).
- The data folder has mode `0700`, the database `0600`. Tests check that no file next to the database contains stored text.
- No export function, no plaintext cache, no logs with content, no telemetry.

## What ADA does not protect

- The number of profiles, their file sizes and when each was last changed are visible in the data folder
- Profiles separate data inside ADA. They are no protection against someone who can delete the files, and your Ollama server sees the requests of all profiles
- Malware running as your user on an unlocked machine
- Memory forensics on a running app. Python cannot reliably wipe the passphrase from memory.
- Someone who watches you type the passphrase
- Access while the app is unlocked: the lock is manual, there is no automatic lock
- A forgotten passphrase means lost data, by design

## Untrusted text

Model answers and web search results are treated as untrusted.

- Answers are shown as styled text only. Links, images and HTML are never interpreted, nothing is clickable and nothing is loaded. The model has no tools and cannot start any action.
- **Web search sends only search terms you confirmed to SearXNG.** Before the confirmation dialog, ADA asks your configured Ollama server for up to two short terms from the latest message, including any quote. Check the terms for personal details and edit them before pressing Search. If the proposal fails or you press Skip, ADA skips the search.
- Web search results are cut to a fixed size, marked as untrusted data in the prompt, used for one answer, not stored, and never given to the memory function.
- Text you quote from an answer goes into your next message like your own text. It is not used for the automatic memory, the memory suggestions or the chat title, but the search-term proposal sees it as part of your message.

## Memory and privacy

- The model can only propose memory changes. A saved note is replaced after you click **Replace**; merges from **Tidy up** are a draft until you press **Save**. New notes are still added automatically. Read what you accept: a model can propose wrong text.
- For these proposals your Ollama server receives your newest message, Base Memory and saved notes (up to about 4,000 characters; all notes for **Tidy up**).
- The profile, original notes and derived summary use the same SQLCipher database as chats. Deleting a chat leaves saved facts in Memory. Editing Memory does not erase the original chat messages or earlier backups.
- Normal chat requests include the full profile and active notes, with up to three matching excerpts from older originals. Saved text is passed as user data. Model prompts and validation cannot rule out misinterpretation or prompt injection. Avoid saving secrets and review the contents periodically.
- Automatic learning runs after a successful normal response. Direct profile changes use the newest text you typed. For some requests that name an existing field, ADA asks the model about that message alone. ADA requires one matching field and the exact new value in your message. Ambiguous or complex existing fields require manual review. Manual suggestions only change the editor draft until you save.
- Other automatic proposals use your newest message and up to 4,000 characters of ordinary notes to reduce duplicates. ADA can append up to five short lines per answer. Saving a manual edit or disabling automatic updates cancels pending automatic proposals and summaries.
- Summary requests contain up to 8,000 characters of older ordinary notes, possibly including the previous summary. They exclude the separate profile and chat history. Information you also put in ordinary notes can be included. ADA checks source coverage, numbers, selected units, negations and word overlap. These checks cannot guarantee accuracy. Failed attempts leave the originals intact. Editing summarized source text invalidates the cached summary.

## Attachments

- Only PNG, JPEG and WebP images chosen in the file dialog or pasted with Ctrl+V are accepted (the clipboard is read only on Ctrl+V; a copied picture is stored as PNG, a copied web address is never loaded), checked by their first bytes, at most 5 MB and 4 per message. The Flatpak gets access to the chosen files only, through the file portal.
- ADA stores them only inside the encrypted database. Deleting the chat deletes them.
- Images of the newest message that has images are sent to your Ollama server, again with each follow-up, if the model can read them. They are not used for memory, chat titles or search terms.
- Documents (`.txt`, `.docx`, `.odt`): ADA reads only the file with the text inside the archive, unpacks nothing to disk, limits sizes and refuses XML with a DTD. Only the extracted text is stored, encrypted. It is sent to your Ollama server with that message and every follow-up in the chat, marked as data. It is not used for memory, chat titles or search terms.
- A document can contain instructions meant for the model, also in text you do not see (hidden or white text). The model has no tools, but its answer can be misleading.
- Showing a picture decodes it with the image libraries of your system or the GNOME runtime. A flaw there could be triggered by a crafted file, so only attach files you trust.

## Network

- ADA uses your configured Ollama and SearXNG addresses and ignores redirects and environment proxies. “Find automatically” checks fixed localhost addresses. Its SearXNG check submits the test query `ada`, which the search service can forward to search engines.
- Only use servers you trust. Your Ollama server receives the chat history and, in normal chats, saved memory. Incognito keeps chat content out of ADA's database and excludes memory. The server still receives the incognito conversation and can log it.
- ADA filters out models marked as remote or tagged for cloud use. Every inference request includes Ollama's `:local` suffix, including titles, search proposals and memory. This requests inference on the configured server. A third-party server can ignore this request. You can also disable cloud features on Ollama itself with `OLLAMA_NO_CLOUD=1`.
- ADA allows HTTP on localhost and loopback addresses. For private IPv4, shared address space and IPv6 unique local addresses, each service needs explicit approval for its exact HTTP address. Other addresses require HTTPS. A private IP alone gives no protection against interception.
- Changing a service address stops the active response and cancels pending automatic tasks. Stop keeps the partial answer already shown. Previously sent data cannot be recalled.
- SearXNG can forward confirmed search terms to its search engines. The engines see the IP address of the machine that runs SearXNG.

## Flatpak permissions

`--socket=wayland`, `--share=network`, `--device=dri`. Nothing else: no X11, no filesystem access, no container sockets, no keyring.

## Supply chain

- The [Flatpak manifest](io.github.AtomicForge.Ada.yaml) installs ADA as Python source with a shell launcher, desktop metadata and PNG/SVG icons. The app includes no model weights or proprietary libraries.
- The manifest pins SHA-256 hashes for three source archives. Tcl 8.6.18 is a build tool. The build regenerates SQLCipher 4.20.0 from upstream, checks both `sqlite3.c` and `sqlite3.h`, then compiles them into the `sqlcipher3` 0.6.5 Python extension. Pip uses the local sources with package indexes and caches disabled. License texts are under `/app/share/licenses`.
- The GNOME 51 runtime supplies Python, GTK, libadwaita and OpenSSL. The runtime and SDK receive updates independently, so the manifest alone does not guarantee byte-identical builds. GPU drivers, Ollama, SearXNG and models are external. Check their licenses separately.
- For releases made with the [publish script](tools/publish-flatpak.sh), use `flatpak remote-info --log REMOTE io.github.AtomicForge.Ada` to find the source commit. A signature identifies the publisher. Independently checking the build still requires reviewing that commit, its dependencies and the build environment.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting (the repository's **Security** tab → **Report a vulnerability**). Please do not post details in a public issue. This is a hobby project: expect a reply in days, not hours.
