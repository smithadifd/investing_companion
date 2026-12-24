import '@testing-library/jest-dom/vitest';

// jsdom has no layout and no scrollIntoView.
Element.prototype.scrollIntoView ??= () => {};

// jsdom knows the dialog element but not these two methods. The stand-ins cover the
// `open` attribute and the `close` event. They do not keep the focus inside, make the
// page behind inert, or draw a backdrop or a top layer: no test can show those.
if (typeof HTMLDialogElement.prototype.showModal !== 'function') {
  HTMLDialogElement.prototype.showModal = function showModal() {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close = function close() {
    if (!this.hasAttribute('open')) return;
    this.removeAttribute('open');
    this.dispatchEvent(new Event('close'));
  };
}
