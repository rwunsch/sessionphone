// A stand-in for the messenger's webxdc.js, for tests/browser/apps.sh only. Like Delta Chat:
// sendUpdate delivers the update back to the listener with the next serial; setUpdateListener
// replays the updates after the serial it is given. window.__sent holds every update the page
// sent, window.__inject(payload) delivers one as if another member (the bot) had sent it,
// window.__rt(object) one realtime message.
(() => {
  // Kept in sessionStorage, so a reload replays the card's updates as the messenger does.
  const log = JSON.parse(sessionStorage.getItem("__log") || "[]"); let listener = null;
  const deliver = u => { log.push(u); sessionStorage.setItem("__log", JSON.stringify(log)); if (listener) listener(u); };
  window.__sent = [];
  window.webxdc = {
    selfAddr: "robert@example.invalid", selfName: "Robert",
    sendUpdate(update, descr) {
      window.__sent.push({ payload: JSON.parse(JSON.stringify(update.payload)), info: descr });
      setTimeout(() => deliver({ ...update, serial: log.length + 1, max_serial: log.length + 1 }), 0);
    },
    // The realtime channel: window.__rt(object) sends one message to the page's listener.
    joinRealtimeChannel() {
      let l = null; window.__rt = obj => l && l(new TextEncoder().encode(JSON.stringify(obj)));
      return { setListener(f) { l = f; }, send() {}, leave() { l = null; } };
    },
    setUpdateListener(cb, serial = 0) {
      listener = cb; for (const u of log) if (u.serial > serial) cb(u);
      return Promise.resolve();
    },
  };
  window.__inject = payload => deliver({ payload, serial: log.length + 1, max_serial: log.length + 1 });
})();
