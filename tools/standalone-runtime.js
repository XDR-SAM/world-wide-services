(() => {
  const assets = JSON.parse(document.getElementById('preview-assets').textContent);
  const attributeNames = ['srcset', 'poster', 'src', 'data-src'];

  function loadImages(root) {
    for (const name of attributeNames) {
      const marker = `data-preview-${name}`;
      for (const element of root.querySelectorAll(`[${marker}]`)) {
        const value = element.getAttribute(marker);
        if (name === 'srcset') {
          const sources = JSON.parse(value).map(([key, size]) => `${assets[key]} ${size}`);
          if (sources.length) element.setAttribute(name, sources.join(', '));
        } else {
          element.setAttribute(name, assets[value]);
        }
        element.removeAttribute(marker);
      }
    }
  }

  loadImages(document);

  const hero = document.querySelector('[data-preview-hero]');
  if (hero && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    hero.load();
    hero.play().catch(() => {});
  }

  const template = document.getElementById('preview-mobile-menu');
  const open = document.querySelector('button[aria-label="Open menu"]');
  let menu;

  function closeMenu() {
    menu?.remove();
    menu = undefined;
    open?.focus();
  }

  open?.addEventListener('click', () => {
    if (!template || menu) return;
    const fragment = template.content.cloneNode(true);
    loadImages(fragment);
    menu = fragment.firstElementChild;
    document.body.append(fragment);
    const close = menu?.querySelector('button[aria-label="Close menu"]');
    close?.addEventListener('click', closeMenu);
    close?.focus();
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && menu) closeMenu();
  });

  document.addEventListener('click', (event) => {
    if (event.target.closest('[data-original-href]')) event.preventDefault();
  });

  document.addEventListener('submit', (event) => {
    event.preventDefault();
  }, true);
})();
