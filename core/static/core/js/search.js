const searchBox = document.querySelector('[data-suggestions-url]');
const searchInput = searchBox.querySelector('input[type="search"]');
const suggestions = searchBox.querySelector('ul');
let searchTimer;
let pendingSearch;

function hideSuggestions() {
  clearTimeout(searchTimer);
  pendingSearch?.abort();
  suggestions.hidden = true;
}

searchInput.addEventListener('input', () => {
  hideSuggestions();
  const query = searchInput.value.trim();
  if (query.length < 2) return;

  searchTimer = setTimeout(async () => {
    const request = new AbortController();
    pendingSearch = request;
    const url = new URL(searchBox.dataset.suggestionsUrl, location.origin);
    url.searchParams.set('q', query);
    try {
      const response = await fetch(url, { signal: request.signal });
      if (!response.ok) return;
      const { results } = await response.json();
      if (request.signal.aborted) return;

      suggestions.replaceChildren();
      for (const result of results) {
        const row = document.createElement('li');
        row.className = 'list-group-item p-0';
        const link = document.createElement('a');
        link.className = 'd-block px-3 py-2 text-decoration-none';
        link.href = result.url;
        link.textContent = result.title;
        row.append(link);
        suggestions.append(row);
      }
      if (results.length === 0) {
        const row = document.createElement('li');
        row.className = 'list-group-item text-muted';
        row.textContent = 'Совпадений нет.';
        suggestions.append(row);
      }
      suggestions.hidden = false;
    } catch (error) {
      if (error.name !== 'AbortError') suggestions.hidden = true;
    }
  }, 300);
});

searchBox.addEventListener('focusout', (event) => {
  if (!searchBox.contains(event.relatedTarget)) hideSuggestions();
});
searchBox.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !suggestions.hidden) {
    event.preventDefault();
    searchInput.focus();
    hideSuggestions();
  }
  if (event.key === 'ArrowDown' && event.target === searchInput && !suggestions.hidden) {
    event.preventDefault();
    suggestions.querySelector('a')?.focus();
  }
});
