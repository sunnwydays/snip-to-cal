# Jarvis Muse for Brave

This folder keeps its original name so the unpacked extension keeps its ID. The toolbar button reconnects the extension. It no longer sends a test prompt.

1. In `brave://extensions`, enable Developer mode and load this folder unpacked. If the test extension is installed, use its reload arrow. Allow the native messaging permission when Brave asks.
2. Copy the extension ID. From the project root, run `.venv\Scripts\python.exe muse.py --install EXTENSION_ID` with that ID. This registers the host for the current Windows user. Repeat after moving the repo or changing the ID.
3. Click the extension if it says **OFF**. Restart Jarvis from the tray after changes to Python. Reload the extension after changes to the host or JavaScript.
4. Open one signed-in Muse tab. Try "Ask Muse what is 17 plus 25", "Muse what is 17 plus 25" or "m what is 17 plus 25". A selected tab on a different Windows desktop works. A focused window or an inactive loaded tab also accepts requests. If Brave freezes or discards the tab, open it again first. Check for a single sent message and a reply card. **Open Muse** returns to that tab.

The extension appends a pair of random boundary labels to the instructions. Jarvis displays only the text Muse returns between them. An incomplete or differently formatted reply can time out. **Check reply** looks for the original answer again without resending. If Muse stalls at "Still sending", bringing Brave forward may help. Check Muse before repeating any request, especially one that changes something.

The host uses Chrome Native Messaging and a per-user authenticated named pipe. The launcher, manifest and private pipe key live under `%LOCALAPPDATA%\Jarvis\Muse`. The host manifest allows only the installed extension ID. No network listener or browser debugging port is needed.

To uninstall, remove the extension, the current user's `Software\Google\Chrome\NativeMessagingHosts\com.jarvis.muse` registry key and the generated Muse folder above.
