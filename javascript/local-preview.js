(() => {
  const archivedHosts = new Set([
    'cdn.trustindex.io', 'trustindex.s3.amazonaws.com', 'fonts.googleapis.com', 'fonts.gstatic.com',
    'images.unsplash.com', 'i.ytimg.com', 'img.youtube.com', 'lh3.googleusercontent.com',
    'customer-e9jk1s2zclj8jphi.cloudflarestream.com',
  ]);
  const attributes = new Set(['src', 'href', 'poster', 'data-src']);

  function archiveUrl(value) {
    if (typeof value !== 'string' || !/^(https?:)?\/\//.test(value)) return value;
    let url;
    try {
      url = new URL(value, location.href);
    } catch {
      return value;
    }
    if (archivedHosts.has(url.hostname) ||
        (url.hostname.endsWith('.supabase.co') && url.pathname.startsWith('/storage/v1/object/public/')) ||
        url.hostname.endsWith('.r2.dev')) {
      return `${location.origin}/_mirror/${url.hostname}${url.pathname}${url.search}${url.hash}`;
    }
    return value;
  }

  const fetchNative = window.fetch;
  window.fetch = function (input, options) {
    if (input instanceof Request) {
      const mapped = archiveUrl(input.url);
      return fetchNative.call(this, mapped === input.url ? input : new Request(mapped, input), options);
    }
    return fetchNative.call(this, archiveUrl(input instanceof URL ? input.href : input), options);
  };

  const open = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...options) {
    return open.call(this, method, archiveUrl(url instanceof URL ? url.href : url), ...options);
  };

  const setAttribute = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    return setAttribute.call(this, name, attributes.has(name) && this.localName !== 'a' ? archiveUrl(value) : value);
  };

  for (const [element, property] of [
    [HTMLImageElement, 'src'], [HTMLMediaElement, 'src'], [HTMLSourceElement, 'src'],
    [HTMLScriptElement, 'src'], [HTMLLinkElement, 'href'], [HTMLVideoElement, 'poster'],
  ]) {
    const native = Object.getOwnPropertyDescriptor(element.prototype, property);
    Object.defineProperty(element.prototype, property, {
      ...native,
      set(value) { return native.set.call(this, archiveUrl(value)); },
    });
  }

  document.addEventListener('submit', (event) => {
    event.preventDefault();
    event.stopImmediatePropagation();
    window.alert('This is a local preview. No information was submitted.');
  }, true);
})();
