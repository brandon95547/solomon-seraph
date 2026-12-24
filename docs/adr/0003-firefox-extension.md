# 3. One extension, two browsers

## Context

Solomon works Chrome's pages through an extension that uses Chrome's debugger for
real mouse and keyboard input. The user wants the same in Firefox. Firefox gives
extensions no debugger, wants its own manifest at the top of the folder, and names
each installed extension with a random id.

## Decision

- What both browsers do (the command loop, listing the page, telling what a step
  changed) is one set of files in `extension/`. How a click, a key, a file or a
  picture reaches the page is each browser's "hands": `chrome-hands.js` and
  `firefox/hands.js`.
- In Firefox, input is made in the page itself, and what the browser would do with it
  (moving the focus, editing, sending a form) is done there too.
- `scripts/build_firefox_extension.py` puts the Firefox folder and package together.
  Its version is the Chrome manifest's, so there is one to change.
- The Firefox manifest is version 2, for a background page that is always there.
  Under version 3 Firefox stops an idle one, and Solomon would lose its line.
- The server keeps one line per browser, told apart by the request's Origin. "Browser"
  means the one last looked at, else Chrome, else Firefox.

## Consequences

- A page that checks that input is real (`isTrusted`) ignores Solomon in Firefox.
- Any extension the user installs in Firefox could ask the server for commands; no web
  page can. Chrome's fixed id still lets only Solomon's own in.
- Firefox installs the package for good only once Mozilla has signed it.
