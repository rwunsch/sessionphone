### The Questions app answers more than yes or no

- A question may carry its own choices (`"options": ["A", "B"]`); they
  replace Yes and No on the card.
- Every question also has an Explain button and a text box with Send, so a
  person can ask for more before deciding, or answer in their own words.
- A tap goes back as before, `{kind: "answer", set, n, value}`: the value is
  `yes`, `no`, one of the choices, `explain`, or `text` with the words in
  `text`. Yes to all and No to all show only when every question is a plain
  yes/no.
