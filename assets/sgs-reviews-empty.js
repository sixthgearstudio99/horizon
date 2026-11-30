/*
 * SixthGear Studios: marks a Judge.me review widget that has no reviews yet with
 * .sgs-reviews-empty, so its section can be hidden (assets/sgs-judgeme.css). Judge.me's classic widget carries data-number-of-reviews, which
 * the CSS reads directly; this covers newer markup that doesn't. Judge.me renders after the
 * page loads, so the page is watched for a while.
 */
(() => {
  const WIDGETS = '.jdgm-widget, .jdgm-rev-widg, .jdgm-review-widget, [class*="jdgm-review-widget"]';
  const REVIEW_ITEMS = '.jdgm-rev, [class*="jdgm-rev__"][class*="item"], [itemprop="review"]';

  const isEmpty = (widget) => {
    const holder = widget.matches('[data-number-of-reviews]') ? widget : widget.querySelector('[data-number-of-reviews]');
    if (holder) return Number(holder.getAttribute('data-number-of-reviews')) === 0;
    if (widget.querySelector(REVIEW_ITEMS)) return false;
    const text = (widget.textContent || '').toLowerCase();
    return /be the first to (write|leave)|no reviews yet|(^|[^0-9])0 reviews/.test(text);
  };

  // Never both: with reviews, any "Be the first to write a review" text is hidden; with none,
  // the stars are (assets/sgs-judgeme.css hides stars inside .sgs-reviews-empty)
  const FIRST = /be the first to (write|leave)/i;
  const hideFirstPrompt = (widget) => {
    widget.querySelectorAll('*').forEach((el) => {
      const own = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(' ');
      if (FIRST.test(own)) el.classList.add('sgs-first-review-hidden');
    });
  };

  const check = () => {
    document.querySelectorAll(WIDGETS).forEach((widget) => {
      const empty = isEmpty(widget);
      widget.classList.toggle('sgs-reviews-empty', empty);
      if (!empty) hideFirstPrompt(widget);
    });
  };

  check();
  let timer;
  const observer = new MutationObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(check, 120);
  });
  observer.observe(document.body, { childList: true, subtree: true });
  // Long enough for Judge.me to render; a review posted later reloads the page anyway
  setTimeout(() => observer.disconnect(), 20000);
})();
