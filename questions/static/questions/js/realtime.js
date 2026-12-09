const answerSection = document.querySelector('[data-realtime-url]');
const answerList = answerSection.querySelector('[data-answer-list]');
const answerCount = answerSection.querySelector('[data-answer-count]');
const pagination = answerSection.querySelector('[data-answer-pagination]');
const notice = answerSection.querySelector('[data-new-answer-notice]');
const noticeText = notice.querySelector('[data-answer-notice-text]');
const noticeLink = notice.querySelector('[data-answer-notice-link]');
let answerRevision = 0;
document.addEventListener('answer-state-changed', () => { answerRevision += 1; });
const webSocketUrl = new URL(answerSection.dataset.realtimeUrl, location.href);
if (webSocketUrl.protocol === 'https:') webSocketUrl.protocol = 'wss:';
if (webSocketUrl.protocol === 'http:') webSocketUrl.protocol = 'ws:';

const centrifuge = new Centrifuge(webSocketUrl.href, {
  getToken: async () => {
    const response = await fetch(answerSection.dataset.realtimeTokenUrl, { cache: 'no-store' });
    if (!response.ok) throw new Error('Не удалось получить токен подключения.');
    return (await response.json()).token;
  },
});

function showNotice(message, answerId) {
  noticeText.textContent = message;
  noticeLink.hidden = !answerId;
  if (answerId) {
    noticeLink.href = answerSection.dataset.answerPermalink.replace(/\/0\/$/, `/${answerId}/`);
  }
  notice.hidden = false;
}

async function refreshAnswerPage() {
  const url = new URL(answerSection.dataset.liveAnswersUrl, location.href);
  url.search = location.search;
  url.searchParams.set('page', answerSection.dataset.answerPage);
  let revision;
  let data;
  do {
    revision = answerRevision;
    const response = await fetch(url, { cache: 'no-store' });
    if (!response.ok) throw new Error('Не удалось обновить ответы.');
    data = await response.json();
  } while (revision !== answerRevision);

  answerList.innerHTML = data.html;
  answerCount.textContent = data.count;
  pagination.innerHTML = data.pagination;
  answerSection.dataset.answerPage = data.page;
  return data;
}

function showsAnswer(answerId) {
  return Boolean(document.getElementById(`answer-${answerId}`));
}

async function showNewAnswer(answerId) {
  if (answerSection.dataset.answerPage === '1') {
    if (showsAnswer(answerId)) return;
    await refreshAnswerPage();
    if (showsAnswer(answerId)) return;
  }
  showNotice('Появился новый ответ.', answerId);
}

let updates = Promise.resolve();
function queueUpdate(update) {
  updates = updates.then(update).catch(() => {
    showNotice('Не удалось обновить ответы.');
  });
}

centrifuge.on('connected', () => {
  queueUpdate(async () => {
    const previousCount = Number(answerCount.textContent);
    const data = await refreshAnswerPage();
    if (data.count > previousCount && data.latest_answer_id && !showsAnswer(data.latest_answer_id)) {
      showNotice('Появился новый ответ.', data.latest_answer_id);
    }
  });
});
centrifuge.on('publication', ({ channel, data }) => {
  if (channel !== answerSection.dataset.questionChannel) return;
  if (!Number.isSafeInteger(data?.answer_id) || data.answer_id < 1) return;
  queueUpdate(() => showNewAnswer(data.answer_id));
});
centrifuge.connect();
