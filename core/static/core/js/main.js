document.addEventListener('DOMContentLoaded', () => {
  const avatarInput = document.querySelector('input[type="file"][name="avatar"]');
  const avatarPreview = document.getElementById('avatarPreview');
  let previewUrl;
  if (avatarInput && avatarPreview) {
    const original = avatarPreview.src;
    avatarInput.addEventListener('change', () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      const file = avatarInput.files[0];
      previewUrl = file ? URL.createObjectURL(file) : undefined;
      avatarPreview.src = previewUrl || original;
    });
  }

  async function send(form, submitter, voteValue) {
    const data = new FormData(form, submitter);
    if (voteValue !== undefined) data.set('value', voteValue);
    const response = await fetch(form.action, {
      method: 'POST',
      headers: { Accept: 'application/json' },
      body: data,
    });
    if (response.status === 401) {
      const login = new URL(document.body.dataset.loginUrl, window.location.origin);
      login.searchParams.set('next', location.pathname + location.search + location.hash);
      window.location.assign(login);
      return null;
    }
    const result = await response.json().catch(() => null);
    if (!response.ok || !result) {
      throw new Error(result?.error || 'Не удалось сохранить изменение. Попробуйте ещё раз.');
    }
    return result;
  }

  function showError(element, error) {
    element.textContent = error.message || 'Проверьте соединение и попробуйте ещё раз.';
    element.hidden = false;
  }

  function updateVote(form, buttons, result) {
    form.querySelector('.vote-count').textContent = result.rating;
    form.classList.toggle('voted-up', result.value === 1);
    form.classList.toggle('voted-down', result.value === -1);
    buttons.forEach((button) => {
      const selected = Number(button.value) === result.value;
      button.disabled = false;
      button.setAttribute('aria-pressed', String(selected));
      button.title = selected ? 'Убрать оценку' : '';
    });
  }

  function currentVoteForm(form) {
    if (form.isConnected) return form;
    return Array.from(document.querySelectorAll('[data-vote]'))
      .find((candidate) => candidate.action === form.action);
  }

  const pendingVotes = new Set();
  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (!form.matches('[data-vote]')) return;
    event.preventDefault();
    const action = form.action;
    if (pendingVotes.has(action) || !event.submitter || event.submitter.disabled) return;
    pendingVotes.add(action);
    const error = form.querySelector('[data-ajax-error]');
    const buttons = Array.from(form.querySelectorAll('button[type="submit"]'));
    error.hidden = true;
    const previous = buttons.map((button) => button.disabled);
    try {
      const selected = event.submitter.getAttribute('aria-pressed') === 'true';
      const response = send(form, event.submitter, selected ? '0' : event.submitter.value);
      buttons.forEach((button) => { button.disabled = true; });
      const result = await response;
      if (result) {
        const current = currentVoteForm(form);
        if (current) updateVote(current, current.querySelectorAll('button[type="submit"]'), result);
        if (form.closest('[data-answer-id]')) document.dispatchEvent(new Event('answer-state-changed'));
      }
    } catch (failure) {
      buttons.forEach((button, index) => { button.disabled = previous[index]; });
      const current = currentVoteForm(form);
      if (current) showError(current.querySelector('[data-ajax-error]'), failure);
    } finally {
      pendingVotes.delete(action);
    }
  });

  let accepting = false;
  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (!form.matches('[data-accept-answer]')) return;
    event.preventDefault();
    if (accepting || !event.submitter || event.submitter.disabled) return;
    accepting = true;
    const acceptForms = Array.from(document.querySelectorAll('[data-accept-answer]'));
    const acceptButtons = acceptForms.map((candidate) => candidate.querySelector('button'));
    acceptForms.forEach((candidate) => {
      candidate.querySelector('[data-ajax-error]').hidden = true;
    });
    const previous = acceptButtons.map((button) => button.disabled);
    try {
      const response = send(form, event.submitter);
      acceptButtons.forEach((button) => { button.disabled = true; });
      const result = await response;
      if (!result) return;
      document.dispatchEvent(new Event('answer-state-changed'));
      document.querySelectorAll('[data-answer-id]').forEach((card) => {
        const selected = card.dataset.answerId === String(result.answer_id);
        card.classList.toggle('border-success', selected);
        card.querySelector('[data-correct-badge]').hidden = !selected;
        const button = card.querySelector('[data-accept-answer] button');
        if (button) {
          button.disabled = selected;
          button.textContent = selected ? 'Ответ уже выбран' : 'Отметить верным';
        }
      });
    } catch (failure) {
      acceptButtons.forEach((button, index) => { button.disabled = previous[index]; });
      showError(form.querySelector('[data-ajax-error]'), failure);
    } finally {
      accepting = false;
    }
  });
});
