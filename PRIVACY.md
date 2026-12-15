# Privacy Policy

**Desktop Scriptures** · Last updated: 2026-12-14

Desktop Scriptures is a free, open-source study app. It has no accounts, no
analytics, no ads, and no telemetry, and the project runs no server that
receives your study data. This page lists everything the app stores and
everything it can send, who it goes to, and how to turn each part off.

Questions: open an issue at
<https://github.com/kz6fittycent/Desktop-Scriptures/issues>.

## What stays on your computer

Your notes, Journal, tags, highlights, reading log and streak, your own
cross-references, Talk Prep sessions, settings, and the optional study index
are stored in local SQLite files in the app's data folder:

| Platform | Folder |
| --- | --- |
| Windows | `%APPDATA%\Desktop Scriptures` |
| macOS | `~/Library/Application Support/Desktop Scriptures` |
| Linux (snap) | `~/snap/desktop-scriptures/common` |
| Linux (other) | `~/.local/share/desktop-scriptures` |

The app also keeps a small technical log (errors and crashes) in its log
folder. None of this leaves your computer unless you use one of the features
below.

## What can leave your computer

Each of these is listed with what is sent, where, and how to switch it off.

### Talk and article citation updates (on by default)

About once a day the app downloads a public file of General Conference talk
and Ensign/Liahona article citations from this project's GitHub releases.
It is a plain download: nothing about you or your study data is sent, beyond
what any web request carries (your IP address, seen by GitHub).

Switch off: **Menu → View → Download New Talks and Articles**.

### App update check (Windows and macOS, on by default)

About once a day the app asks GitHub for the newest release's version number
to show an **Update Available** button. Nothing is downloaded or installed
for you, and nothing about you is sent beyond your IP address.

Switch off: **Menu → View → Check for App Updates**.

### Landing-page extras and the Conference reminder (off by default)

Each of these is its own toggle under **Menu → View**, off until you turn it
on. When on, the app reads a public page and sends nothing about you beyond
your IP address:

- **Show Church News Headline:** the latest headline from Church News'
  public RSS feed (thechurchnews.com).
- **Show Come Follow Me Helper:** this year's Come Follow Me manual page on
  churchofjesuschrist.org, to show this week's lesson and scripture block.
- **Show Inspirational Message:** the featured message on
  churchofjesuschrist.org's homepage.
- **Show General Conference Reminder:** the broadcasts page on
  churchofjesuschrist.org, only in the weeks before a Conference, for the
  announced dates.

The Temple Recommend and Family History reminders don't use the network.

### Voice downloads (only when you ask)

Read-aloud voices are downloaded from Hugging Face only when you pick one in
**Menu → Voice → Download or Remove Voices...**. Reading aloud itself runs
entirely on your computer.

### Sync (off until you set it up)

The app never connects to a cloud service itself. If you choose a sync
folder in **Menu → Sync → Sync Options...**, the app writes one JSON file
per device (`device-<id>.json`) into that folder. It contains your notes,
Journal entries, tags, highlights, reading log, and your own
cross-references, plus Talk Prep sessions only if you turn on **Menu → Sync →
Sync Talk Prep Sessions**. API keys and other settings are never written to
the sync folder.

Whatever cloud client you already use (Nextcloud, OneDrive, Google Drive,
iCloud, Dropbox, ...) uploads that folder under its own terms and privacy
policy. The files are plain JSON, not encrypted by the app.

Sync runs only when you set the folder or click **Menu → Sync → Sync Now**;
there is no background syncing. To stop, don't sync, and delete the
`device-*.json` files from the folder to remove the copies there.

### AI features (off until you set them up)

AI-assisted search, Study Ask, Talk Prep, and building the study index work
only after you choose an AI provider and switch them on in **Menu → AI
Integration**. You choose the provider: a local server on your own computer
(Ollama, LM Studio, llama.cpp, ...), in which case nothing leaves your
machine, or a hosted service (OpenAI, Anthropic, Google Gemini, Groq,
Mistral, OpenRouter, or any OpenAI-compatible address you enter).

When you use these features, the app sends that provider:

- **Chat requests:** your question (or your Talk Prep answers, such as the
  topic and direction of your talk) and the candidate passages the app found
  for it: scripture verses, talk and article titles/speakers/citations, and,
  for Study Ask, matching notes of your own.
- **Embedding requests (building the study index or searching it):** the
  text of the pieces being indexed: scripture and other bundled texts,
  talk/article metadata, lexicon entries, and your notes. Journal entries are
  never included.

A hosted provider handles that data under its own privacy policy and
retention terms; read them before choosing one.

**API keys** are entered by you, stored only in the app's local database on
your computer (not encrypted), sent only to the provider address you
entered, and never synced, logged, or included in bug reports.

Switch off: untick **Enable AI-assisted search** in **Menu → AI Integration →
AI Settings...**. Clear the key fields there to remove saved keys, and use
**Delete Index** in **Menu → AI Integration → Build Study Index...** to remove
the study index.

### Bug reports (only when you click Submit)

**Menu → Help → Report a Bug...** sends nothing until you click **Submit**.
It then sends your description (optional), the app version, your operating
system and version, and the app's technical log. Home-folder paths in the log
are replaced with `~` so your username isn't included. Your notes, Journal,
and API keys are never included.

The report goes to the project's relay on Cloudflare Workers, which uses your
IP address only for rate limiting and does not store it, and files the
report as a **public** issue on this project's GitHub. If sending fails, the
report is saved in the log folder and retried on the next few launches, then
dropped after 30 days.

To have a report removed, comment on its issue or open a new one asking for
it to be deleted.

## Consent

Apart from the two daily checks above (which send nothing about you and can
be switched off), every feature that sends data is off until you turn it on,
and the screens that set them up say what will be sent.

## Retention and deletion

The project keeps no copy of your data. To delete everything:

- Uninstall the app and delete its data folder (table above).
- Delete the `device-*.json` files from your sync folder, if you used sync.
- Ask any hosted AI provider you used to delete your data under its own
  policy.
- Ask for a bug report's GitHub issue to be deleted, as above.

## Children

The app collects no personal information from anyone, including children.

## Changes

Changes to this policy are made in this file, and its history is public in
the repository.
