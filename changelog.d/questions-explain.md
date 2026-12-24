### Changed

- The Questions app: every question has a third button, **Explain** (sent as
  `value: "explain"`), and "Yes/No to all" became **Rest as recommended**,
  **Rest yes** and **Rest no**, which answer only the questions not tapped yet,
  each by its own recommendation for the first, and never overwrite an Explain.
  The README describes the app for the first time.
- Named choices: an item with `"options"` shows them as buttons instead of Yes
  and No (`rec` names one), and every question has a free-text answer
  (`value: "text"`, the words in `text`).
