// Loaded before the page is drawn, so a chosen theme does not flash. Without a choice, the system decides.
const chosen = localStorage.getItem('theme');
if (['light', 'dark'].includes(chosen)) document.documentElement.dataset.theme = chosen;
