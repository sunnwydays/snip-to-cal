# Jarvis Muse for Brave

Load this directory unpacked in Brave. Keep the folder name stable because moving the directory can change the extension ID used by the Windows host.

- [Enable Muse and test the connection](../../docs/muse.md#enable-muse-in-brave)
- [How a request and reply travel](../../docs/muse.md#follow-one-request)
- [Troubleshooting](../../docs/muse.md#troubleshooting) and [removal](../../docs/muse.md#registration-and-removal)

[worker.js](worker.js) connects to the host and targets the tab. [chat.js](chat.js) interacts with the page. The extension button reconnects the host without sending a prompt.
