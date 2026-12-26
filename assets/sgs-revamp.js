/**
 * SixthGear Studios: the storefront's own small behaviours.
 *  - Quick add: [data-rv-quick] opens a sheet with the print's sizes and live prices, fetched from
 *    sections/sgs-quick-add.liquid. Without this script the link simply opens the product page.
 *  - Buy forms: [data-rv-buy] keeps the shown price in step with the chosen size and adds to the cart
 *    in place, telling the rest of the theme the way the product form does (cart lines update event).
 *  - Cart drawer suggestions: [data-rv-add] adds one print in one tap.
 *  - Tabs: [data-rv-tabs] on the homepage shelf. Without this script each tab is a collection link.
 */
import { CartLinesUpdateEvent, CartErrorEvent } from '@shopify/events';

const routes = () => window.Theme?.routes || {};
const FAILED = 'That didn’t go into your cart. Please try again.';

async function readCart() {
  const response = await fetch(`${routes().cart_url || '/cart'}.js`, { headers: { Accept: 'application/json' } });
  return response.json();
}

/** Adds one variant. Resolves to '' on success, else the message to show. */
async function addToCart(id) {
  const sections = new Set();
  document.querySelectorAll('cart-items-component').forEach((el) => {
    if (el.dataset.sectionId) sections.add(el.dataset.sectionId);
  });
  const deferred = CartLinesUpdateEvent.createPromise();
  // From <body>, not the button: inside the drawer the event would count as the cart's own change
  document.body.dispatchEvent(
    new CartLinesUpdateEvent({
      action: 'add',
      context: 'product',
      lines: [{ merchandiseId: String(id), quantity: 1 }],
      promise: deferred.promise,
    })
  );
  try {
    const response = await fetch(routes().cart_add_url || '/cart/add.js', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ items: [{ id: Number(id), quantity: 1 }], sections: [...sections].join(',') }),
    });
    const data = await response.json();
    const cart = await readCart();
    const failed = !response.ok || Boolean(data.status);
    if (failed) {
      document.body.dispatchEvent(
        new CartErrorEvent({ error: data.message || FAILED, code: 'INVALID', detail: { description: data.description, errors: data.errors } })
      );
    }
    deferred.resolve({
      cart: CartLinesUpdateEvent.createCartFromAjaxResponse(cart),
      detail: { items: cart.items, source: 'sgs-revamp', itemCount: 1, sections: failed ? undefined : data.sections, didError: failed },
    });
    return failed ? data.description || FAILED : '';
  } catch (error) {
    deferred.reject(error);
    return FAILED;
  }
}

function openCart() {
  const drawer = document.getElementById('cart-drawer');
  if (drawer && typeof drawer.open === 'function') {
    requestAnimationFrame(() => {
      if (!drawer.isOpen) drawer.open();
    });
  } else {
    window.location.href = routes().cart_url || '/cart';
  }
}

/* ---------- Quick add ---------- */
const sheet = document.getElementById('RvQuick');
const sheetBody = sheet?.querySelector('[data-rv-quick-body]');
let request;

async function openQuick(url, size) {
  request?.abort();
  request = new AbortController();
  const { signal } = request;
  sheet.classList.add('is-loading');
  if (!sheet.open) {
    sheetBody.replaceChildren();
    sheet.showModal();
  }
  try {
    const target = new URL(url, window.location.origin);
    target.searchParams.set('section_id', 'sgs-quick-add');
    const response = await fetch(target, { signal });
    if (!response.ok) throw new Error(String(response.status));
    const html = new DOMParser().parseFromString(await response.text(), 'text/html');
    const fresh = html.querySelector('.rv-sheet');
    if (!fresh) throw new Error('empty');
    sheetBody.replaceChildren(document.importNode(fresh, true));
    // Changing the finish keeps the size
    if (size) {
      const match = [...sheetBody.querySelectorAll('.rv-pill__size')].find((el) => el.textContent.trim() === size);
      const input = match?.closest('label')?.querySelector('input:not(:disabled)');
      if (input) {
        input.checked = true;
        input.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
    sheet.classList.remove('is-loading');
    sheetBody.querySelector('#RvQuickTitle')?.focus({ preventScroll: true });
  } catch (error) {
    // The product page always works
    if (error.name !== 'AbortError') window.location.href = url;
  }
}

sheet?.addEventListener('close', () => {
  request?.abort();
  sheet.classList.remove('is-loading');
});
sheet?.addEventListener('click', (event) => {
  // A tap on the backdrop lands on the dialog itself
  if (event.target === sheet || event.target.closest('[data-rv-quick-close]')) sheet.close();
});

/* ---------- Clicks, wherever the element came from ---------- */
document.addEventListener('click', async (event) => {
  if (!(event.target instanceof Element) || event.defaultPrevented) return;

  const quick = event.target.closest('[data-rv-quick]');
  if (quick && sheet && !event.metaKey && !event.ctrlKey && !event.shiftKey && event.button === 0) {
    event.preventDefault();
    openQuick(quick.dataset.rvQuick, quick.closest('.rv-sheet')?.querySelector('label:has(:checked) .rv-pill__size')?.textContent.trim());
    return;
  }

  const add = event.target.closest('[data-rv-add]');
  if (add && add.getAttribute('aria-disabled') !== 'true') {
    add.setAttribute('aria-disabled', 'true');
    const label = add.firstChild;
    const text = label.textContent;
    label.textContent = 'Adding…';
    const problem = await addToCart(add.dataset.rvAdd);
    if (add.isConnected) {
      label.textContent = problem ? 'Try again' : text;
      add.removeAttribute('aria-disabled');
    }
  }
});

/* ---------- Buy forms ---------- */
document.addEventListener('change', (event) => {
  const input = event.target;
  if (!(input instanceof HTMLInputElement) || !input.dataset.now) return;
  const form = input.closest('[data-rv-buy]');
  if (!form) return;
  form.querySelector('[data-rv-now]').textContent = input.dataset.now;
  form.querySelector('[data-rv-was]').textContent = input.dataset.was || '';
  form.querySelector('[data-rv-was-wrap]').hidden = !input.dataset.was;
});

document.addEventListener('submit', async (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || !form.matches('[data-rv-buy]')) return;
  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  const id = new FormData(form).get('id');
  if (!id || button.getAttribute('aria-busy') === 'true') return;
  const status = form.querySelector('[data-rv-status]');
  const text = button.textContent;
  status.textContent = '';
  button.setAttribute('aria-busy', 'true');
  button.textContent = 'Adding…';
  const problem = await addToCart(id);
  button.removeAttribute('aria-busy');
  button.textContent = text;
  if (problem) {
    status.textContent = problem;
    return;
  }
  if (sheet?.open) sheet.close();
  openCart();
});

/* ---------- Tabs ---------- */
function setUpTabs(root) {
  const list = root.querySelector('[data-rv-tablist]');
  if (!list || list.getAttribute('role') === 'tablist') return;
  const tabs = [...list.querySelectorAll('[data-rv-tab]')];
  const panelOf = (tab) => document.getElementById(tab.dataset.rvTab);
  const select = (tab, focus) => {
    tabs.forEach((other) => {
      const on = other === tab;
      other.classList.toggle('is-on', on);
      other.setAttribute('aria-selected', String(on));
      other.tabIndex = on ? 0 : -1;
      panelOf(other).hidden = !on;
    });
    if (focus) tab.focus();
    list.scrollTo?.({ left: tab.offsetLeft - (list.clientWidth - tab.clientWidth) / 2, behavior: 'smooth' });
  };
  list.setAttribute('role', 'tablist');
  tabs.forEach((tab, i) => {
    const panel = panelOf(tab);
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', panel.id);
    tab.setAttribute('aria-selected', String(i === 0));
    tab.tabIndex = i === 0 ? 0 : -1;
    panel.setAttribute('role', 'tabpanel');
    panel.setAttribute('aria-labelledby', tab.id);
    tab.addEventListener('click', (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey) return;
      event.preventDefault();
      select(tab);
    });
    tab.addEventListener('keydown', (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (event.key === ' ') {
        event.preventDefault();
        select(tab);
      } else if (event.key === 'Home' || event.key === 'End') {
        event.preventDefault();
        select(tabs[event.key === 'Home' ? 0 : tabs.length - 1], true);
      } else if (step) {
        event.preventDefault();
        select(tabs[(i + step + tabs.length) % tabs.length], true);
      }
    });
  });
}

const setUpAll = (scope) => scope.querySelectorAll('[data-rv-tabs]').forEach(setUpTabs);
setUpAll(document);
document.addEventListener('shopify:section:load', (event) => setUpAll(event.target));
document.addEventListener('shopify:block:select', (event) => {
  const tab = document.querySelector(`[data-rv-tab="${event.target.id}"]`);
  tab?.click();
});
