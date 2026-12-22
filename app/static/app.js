(() => {
  "use strict";

  const THREADS_KEY = "northstar.support.threads";
  const ACTIVE_THREAD_KEY = "northstar.support.activeThread";

  const state = {
    chatApiKey: "",
    reviewerApiKey: "",
    currentThreadId: sessionStorage.getItem(ACTIVE_THREAD_KEY),
    threadIds: readStoredArray(THREADS_KEY),
    pendingReviews: readStoredArray("northstar.support.pendingReviews"),
    activeReview: null,
    sending: false,
    reviewBusy: false,
    toastTimer: null,
  };

  const ui = {
    sidebar: document.getElementById("sidebar"),
    mobileScrim: document.getElementById("mobileScrim"),
    mobileMenuButton: document.getElementById("mobileMenuButton"),
    newChatButton: document.getElementById("newChatButton"),
    chatNavButton: document.getElementById("chatNavButton"),
    reviewNavButton: document.getElementById("reviewNavButton"),
    threadList: document.getElementById("threadList"),
    recentCount: document.getElementById("recentCount"),
    reviewCount: document.getElementById("reviewCount"),
    reviewQueue: document.getElementById("reviewQueue"),
    reviewQueueCount: document.getElementById("reviewQueueCount"),
    pendingReviewList: document.getElementById("pendingReviewList"),
    activeThreadLabel: document.getElementById("activeThreadLabel"),
    copyThreadButton: document.getElementById("copyThreadButton"),
    messages: document.getElementById("messages"),
    welcomeState: document.getElementById("welcomeState"),
    chatForm: document.getElementById("chatForm"),
    messageInput: document.getElementById("messageInput"),
    sendButton: document.getElementById("sendButton"),
    characterCount: document.getElementById("characterCount"),
    chatNotice: document.getElementById("chatNotice"),
    healthDot: document.getElementById("healthDot"),
    healthLabel: document.getElementById("healthLabel"),
    databaseStatusDot: document.getElementById("databaseStatusDot"),
    databaseStatusLabel: document.getElementById("databaseStatusLabel"),
    settingsButton: document.getElementById("settingsButton"),
    topSettingsButton: document.getElementById("topSettingsButton"),
    settingsDialog: document.getElementById("settingsDialog"),
    settingsForm: document.getElementById("settingsForm"),
    closeSettingsButton: document.getElementById("closeSettingsButton"),
    clearSettingsButton: document.getElementById("clearSettingsButton"),
    chatApiKey: document.getElementById("chatApiKey"),
    reviewerApiKey: document.getElementById("reviewerApiKey"),
    settingsMessage: document.getElementById("settingsMessage"),
    toast: document.getElementById("toast"),
    reviewLookupForm: document.getElementById("reviewLookupForm"),
    reviewThreadId: document.getElementById("reviewThreadId"),
    reviewRequestId: document.getElementById("reviewRequestId"),
    reviewStatus: document.getElementById("reviewStatus"),
    reviewDetails: document.getElementById("reviewDetails"),
    reviewTypeLabel: document.getElementById("reviewTypeLabel"),
    reviewAmount: document.getElementById("reviewAmount"),
    reviewCustomer: document.getElementById("reviewCustomer"),
    reviewOrderId: document.getElementById("reviewOrderId"),
    reviewOrderStatus: document.getElementById("reviewOrderStatus"),
    reviewDelivered: document.getElementById("reviewDelivered"),
    approveButton: document.getElementById("approveButton"),
    rejectButton: document.getElementById("rejectButton"),
  };

  function readStoredArray(key) {
    try {
      const value = JSON.parse(sessionStorage.getItem(key) || "[]");
      if (!Array.isArray(value)) {
        return [];
      }
      if (key === THREADS_KEY) {
        return value.filter((item) => typeof item === "string");
      }
      return value.filter(
        (item) =>
          item &&
          typeof item.thread_id === "string" &&
          typeof item.request_id === "string",
      );
    } catch {
      return [];
    }
  }

  function persistSessionList(key, value) {
    try {
      sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
      showToast("This browser could not save session navigation.", true);
    }
  }

  async function requestJson(url, options = {}) {
    const response = await fetch(url, options);
    let body = {};
    try {
      body = await response.json();
    } catch {
      body = {};
    }

    if (!response.ok) {
      const error = new Error(
        typeof body.detail === "string"
          ? body.detail
          : `Request failed with status ${response.status}.`,
      );
      error.status = response.status;
      throw error;
    }
    return body;
  }

  function setApiHealth(online, message) {
    ui.healthDot.classList.toggle("is-online", online);
    ui.healthDot.classList.toggle("is-offline", !online);
    ui.healthDot.classList.remove("is-checking");
    ui.healthLabel.textContent = message;
    ui.databaseStatusDot.classList.toggle("is-online", online);
    ui.databaseStatusDot.classList.toggle("is-offline", !online);
    ui.databaseStatusLabel.textContent = online ? "Connected" : "Unavailable";
  }

  async function checkApiHealth() {
    try {
      const response = await fetch("/health", { headers: { Accept: "application/json" } });
      if (!response.ok) {
        throw new Error(`Health check returned ${response.status}`);
      }
      setApiHealth(true, "Services online");
    } catch {
      setApiHealth(false, "Services unavailable");
    }
  }

  function showToast(message, isError = false) {
    window.clearTimeout(state.toastTimer);
    ui.toast.textContent = message;
    ui.toast.classList.toggle("is-error", isError);
    ui.toast.hidden = false;
    state.toastTimer = window.setTimeout(() => {
      ui.toast.hidden = true;
    }, 4200);
  }

  function showChatNotice(message) {
    ui.chatNotice.textContent = message;
    ui.chatNotice.hidden = false;
  }

  function clearChatNotice() {
    ui.chatNotice.textContent = "";
    ui.chatNotice.hidden = true;
  }

  function showReviewStatus(message, type = "") {
    ui.reviewStatus.textContent = message;
    ui.reviewStatus.classList.toggle("is-error", type === "error");
    ui.reviewStatus.classList.toggle("is-success", type === "success");
    ui.reviewStatus.hidden = false;
  }

  function clearReviewStatus() {
    ui.reviewStatus.textContent = "";
    ui.reviewStatus.classList.remove("is-error", "is-success");
    ui.reviewStatus.hidden = true;
  }

  function openSettings(message = "") {
    ui.chatApiKey.value = state.chatApiKey;
    ui.reviewerApiKey.value = state.reviewerApiKey;
    ui.settingsMessage.textContent = message;
    if (!ui.settingsDialog.open) {
      ui.settingsDialog.showModal();
    }
    if (!state.chatApiKey) {
      ui.chatApiKey.focus();
    }
  }

  function closeMobileNavigation() {
    ui.sidebar.classList.remove("is-open");
    ui.mobileScrim.hidden = true;
  }

  function updateActiveThreadLabel() {
    if (!state.currentThreadId) {
      ui.activeThreadLabel.textContent = "New conversation";
      ui.copyThreadButton.hidden = true;
      return;
    }
    ui.activeThreadLabel.textContent = state.currentThreadId;
    ui.copyThreadButton.hidden = false;
    ui.copyThreadButton.title = `Copy conversation ID ${state.currentThreadId}`;
  }

  function renderThreadList() {
    ui.threadList.replaceChildren();
    ui.recentCount.textContent = String(state.threadIds.length);
    if (state.threadIds.length === 0) {
      const empty = document.createElement("p");
      empty.className = "thread-list-empty";
      empty.textContent = "Your conversations will appear here.";
      ui.threadList.append(empty);
      return;
    }

    state.threadIds.forEach((threadId, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "thread-button";
      button.classList.toggle("is-active", threadId === state.currentThreadId);

      const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      icon.setAttribute("viewBox", "0 0 20 20");
      icon.setAttribute("aria-hidden", "true");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", "M4 5.5A2.5 2.5 0 0 1 6.5 3h7A2.5 2.5 0 0 1 16 5.5v5a2.5 2.5 0 0 1-2.5 2.5H9l-4 3v-3.8a2.5 2.5 0 0 1-1-2V5.5Z");
      icon.append(path);

      const label = document.createElement("span");
      label.textContent = `Conversation ${state.threadIds.length - index}`;
      button.append(icon, label);
      button.addEventListener("click", () => loadConversation(threadId));
      ui.threadList.append(button);
    });
  }

  function rememberThread(threadId) {
    state.threadIds = [
      threadId,
      ...state.threadIds.filter((existing) => existing !== threadId),
    ].slice(0, 12);
    persistSessionList(THREADS_KEY, state.threadIds);
    state.currentThreadId = threadId;
    sessionStorage.setItem(ACTIVE_THREAD_KEY, threadId);
    updateActiveThreadLabel();
    renderThreadList();
  }

  function setConversation(threadId) {
    state.currentThreadId = threadId;
    if (threadId) {
      sessionStorage.setItem(ACTIVE_THREAD_KEY, threadId);
    } else {
      sessionStorage.removeItem(ACTIVE_THREAD_KEY);
    }
    updateActiveThreadLabel();
    renderThreadList();
  }

  function clearMessages() {
    for (const child of [...ui.messages.children]) {
      if (child !== ui.welcomeState) {
        child.remove();
      }
    }
    ui.welcomeState.hidden = false;
    ui.messages.scrollTop = 0;
  }

  function createMessage(role, content, options = {}) {
    ui.welcomeState.hidden = true;

    const row = document.createElement("div");
    row.className = `message-row ${role}`;
    if (options.notice) {
      row.classList.add("notice-message");
    }
    if (options.error) {
      row.classList.add("error-message");
    }
    row.setAttribute("role", "listitem");

    if (role === "assistant") {
      const avatar = document.createElement("span");
      avatar.className = "message-avatar";
      avatar.setAttribute("aria-hidden", "true");
      avatar.textContent = "✦";
      row.append(avatar);
    }

    const wrap = document.createElement("div");
    wrap.className = "message-content-wrap";
    const meta = document.createElement("div");
    meta.className = "message-meta";
    const author = document.createElement("strong");
    author.textContent = role === "user" ? "You" : "Support assistant";
    const time = document.createElement("span");
    time.textContent = new Intl.DateTimeFormat(undefined, {
      hour: "numeric",
      minute: "2-digit",
    }).format(new Date());
    meta.append(author, time);

    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.textContent = content;
    wrap.append(meta, bubble);
    row.append(wrap);
    ui.messages.append(row);
    ui.messages.scrollTop = ui.messages.scrollHeight;
    return row;
  }

  function showTypingIndicator() {
    ui.welcomeState.hidden = true;
    const row = document.createElement("div");
    row.className = "message-row assistant";
    row.id = "typingIndicator";
    row.setAttribute("role", "status");

    const avatar = document.createElement("span");
    avatar.className = "message-avatar";
    avatar.setAttribute("aria-hidden", "true");
    avatar.textContent = "✦";
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.setAttribute("aria-label", "Assistant is thinking");
    const dots = document.createElement("span");
    dots.className = "typing-dots";
    for (let index = 0; index < 3; index += 1) {
      dots.append(document.createElement("span"));
    }
    bubble.append(dots);
    row.append(avatar, bubble);
    ui.messages.append(row);
    ui.messages.scrollTop = ui.messages.scrollHeight;
  }

  function removeTypingIndicator() {
    document.getElementById("typingIndicator")?.remove();
  }

  function setSending(isSending) {
    state.sending = isSending;
    ui.sendButton.disabled = isSending;
    ui.messageInput.disabled = isSending;
    ui.sendButton.querySelector("span").textContent = isSending ? "Sending" : "Send";
  }

  async function sendMessage(event) {
    event.preventDefault();
    if (state.sending) {
      return;
    }

    const message = ui.messageInput.value.trim();
    if (!message) {
      return;
    }
    if (!state.chatApiKey) {
      openSettings("Enter your Chat API key to start a conversation.");
      return;
    }

    clearChatNotice();
    setSending(true);
    createMessage("user", message);
    ui.messageInput.value = "";
    updateCharacterCount();
    resizeMessageInput();
    showTypingIndicator();

    const body = { message };
    if (state.currentThreadId) {
      body.thread_id = state.currentThreadId;
    }

    try {
      const result = await requestJson("/chat", {
        method: "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
          "X-API-Key": state.chatApiKey,
        },
        body: JSON.stringify(body),
      });
      rememberThread(result.thread_id);
      removeTypingIndicator();

      if (result.status === "awaiting_human_review") {
        createMessage("assistant", result.response, { notice: true });
        if (result.review_request_id) {
          rememberPendingReview(result.thread_id, result.review_request_id);
          ui.reviewThreadId.value = result.thread_id;
          ui.reviewRequestId.value = result.review_request_id;
          showReviewStatus(
            state.reviewerApiKey
              ? "Refund request is waiting for review."
              : "Request saved. Reviewer credentials are needed to view it.",
          );
          if (state.reviewerApiKey) {
            await loadReviewDetails();
          }
        }
      } else {
        createMessage("assistant", result.response);
      }
    } catch (error) {
      removeTypingIndicator();
      createMessage(
        "assistant",
        `I couldn't complete that request. ${error.message}`,
        { error: true },
      );
      if (error.status === 401 || error.status === 503) {
        openSettings(error.message);
      } else {
        showToast(error.message, true);
      }
    } finally {
      setSending(false);
      ui.messageInput.focus();
    }
  }

  function updateCharacterCount() {
    ui.characterCount.textContent = `${ui.messageInput.value.length} / 4000`;
  }

  function resizeMessageInput() {
    ui.messageInput.style.height = "auto";
    ui.messageInput.style.height = `${Math.min(ui.messageInput.scrollHeight, 140)}px`;
  }

  async function loadConversation(threadId) {
    if (state.sending) {
      return;
    }
    setConversation(threadId);
    clearMessages();
    closeMobileNavigation();
    if (!state.chatApiKey) {
      openSettings("Enter your Chat API key to load conversation history.");
      return;
    }

    try {
      const result = await requestJson(
        `/chat/${encodeURIComponent(threadId)}/history?limit=50`,
        {
          headers: {
            Accept: "application/json",
            "X-API-Key": state.chatApiKey,
          },
        },
      );
      clearMessages();
      for (const message of result.messages) {
        createMessage(message.role, message.content);
      }
      if (result.messages.length === 0) {
        ui.welcomeState.hidden = false;
      }
    } catch (error) {
      showToast(`Could not load this conversation. ${error.message}`, true);
      if (error.status === 401 || error.status === 503) {
        openSettings(error.message);
      }
    }
  }

  function startNewConversation() {
    if (state.sending) {
      return;
    }
    setConversation(null);
    clearMessages();
    clearChatNotice();
    closeMobileNavigation();
    ui.messageInput.focus();
  }

  async function copyThreadId() {
    if (!state.currentThreadId) {
      return;
    }
    try {
      await navigator.clipboard.writeText(state.currentThreadId);
      showToast("Conversation ID copied.");
    } catch {
      showToast("Clipboard access is unavailable in this browser.", true);
    }
  }

  function rememberPendingReview(threadId, requestId) {
    const exists = state.pendingReviews.some(
      (item) => item.thread_id === threadId && item.request_id === requestId,
    );
    if (!exists) {
      state.pendingReviews.unshift({ thread_id: threadId, request_id: requestId });
      state.pendingReviews = state.pendingReviews.slice(0, 10);
      persistSessionList("northstar.support.pendingReviews", state.pendingReviews);
    }
    renderPendingReviews();
  }

  function removePendingReview(threadId, requestId) {
    state.pendingReviews = state.pendingReviews.filter(
      (item) => item.thread_id !== threadId || item.request_id !== requestId,
    );
    persistSessionList("northstar.support.pendingReviews", state.pendingReviews);
    renderPendingReviews();
  }

  function renderPendingReviews() {
    ui.pendingReviewList.replaceChildren();
    ui.reviewQueue.hidden = state.pendingReviews.length === 0;
    ui.reviewCount.hidden = state.pendingReviews.length === 0;
    ui.reviewCount.textContent = String(state.pendingReviews.length);
    ui.reviewQueueCount.textContent = String(state.pendingReviews.length);

    for (const review of state.pendingReviews) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "pending-review-item";
      const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      icon.setAttribute("viewBox", "0 0 20 20");
      icon.setAttribute("aria-hidden", "true");
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", "M10 2.5 16 5v4.3c0 4-2.6 6.6-6 8.2-3.4-1.6-6-4.2-6-8.2V5l6-2.5Z");
      icon.append(path);
      const label = document.createElement("span");
      label.textContent = `Review ${review.request_id.slice(0, 8)} · ${review.thread_id.slice(0, 8)}`;
      button.append(icon, label);
      button.addEventListener("click", () => {
        ui.reviewThreadId.value = review.thread_id;
        ui.reviewRequestId.value = review.request_id;
        loadReviewDetails();
      });
      ui.pendingReviewList.append(button);
    }
  }

  async function loadReviewDetails(event) {
    event?.preventDefault();
    const threadId = ui.reviewThreadId.value.trim();
    const requestId = ui.reviewRequestId.value.trim();
    if (!threadId || !requestId) {
      showReviewStatus("Enter both IDs to load a review.", "error");
      return;
    }
    if (!state.reviewerApiKey) {
      openSettings("Enter your Reviewer API key to view refund details.");
      return;
    }

    clearReviewStatus();
    ui.reviewDetails.hidden = true;
    try {
      const review = await requestJson(
        `/chat/${encodeURIComponent(threadId)}/refunds/${encodeURIComponent(requestId)}`,
        {
          headers: {
            Accept: "application/json",
            "X-Reviewer-Key": state.reviewerApiKey,
          },
        },
      );
      state.activeReview = review;
      ui.reviewTypeLabel.textContent =
        review.review_type === "return_review" ? "Return review" : "Refund approval";
      ui.reviewAmount.textContent = review.amount;
      ui.reviewCustomer.textContent = review.customer || "Not provided";
      ui.reviewOrderId.textContent = review.order_id;
      ui.reviewOrderStatus.textContent = review.order_status || "Unknown";
      ui.reviewDelivered.textContent = review.delivered ? "Yes" : "No";
      ui.reviewDetails.hidden = false;
      showReviewStatus("Review details loaded securely.", "success");
    } catch (error) {
      state.activeReview = null;
      showReviewStatus(error.message, "error");
      if (error.status === 401 || error.status === 503) {
        openSettings(error.message);
      }
    }
  }

  async function submitReviewDecision(approved) {
    if (!state.activeReview || state.reviewBusy) {
      return;
    }
    if (!state.reviewerApiKey) {
      openSettings("Enter your Reviewer API key to submit a decision.");
      return;
    }

    state.reviewBusy = true;
    ui.approveButton.disabled = true;
    ui.rejectButton.disabled = true;
    showReviewStatus(approved ? "Submitting approval…" : "Submitting decision…");
    const review = state.activeReview;
    try {
      const result = await requestJson(
        `/chat/${encodeURIComponent(review.thread_id)}/refunds/${encodeURIComponent(review.request_id)}/decision`,
        {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
            "X-Reviewer-Key": state.reviewerApiKey,
          },
          body: JSON.stringify({ approved }),
        },
      );
      removePendingReview(review.thread_id, review.request_id);
      state.activeReview = null;
      ui.reviewDetails.hidden = true;
      showReviewStatus(result.response, "success");
      if (state.currentThreadId === review.thread_id) {
        createMessage("assistant", result.response);
      }
    } catch (error) {
      showReviewStatus(error.message, "error");
      if (error.status === 401 || error.status === 503) {
        openSettings(error.message);
      }
    } finally {
      state.reviewBusy = false;
      ui.approveButton.disabled = false;
      ui.rejectButton.disabled = false;
    }
  }

  function saveSettings(event) {
    event.preventDefault();
    state.chatApiKey = ui.chatApiKey.value.trim();
    state.reviewerApiKey = ui.reviewerApiKey.value.trim();
    ui.settingsMessage.textContent = "";
    ui.settingsDialog.close();
    showToast(
      state.chatApiKey || state.reviewerApiKey
        ? "Connection credentials are ready for this tab."
        : "No credentials were entered.",
    );

    if (state.currentThreadId && state.chatApiKey && ui.welcomeState.hidden === false) {
      loadConversation(state.currentThreadId);
    }
    if (
      state.reviewerApiKey &&
      ui.reviewThreadId.value.trim() &&
      ui.reviewRequestId.value.trim()
    ) {
      loadReviewDetails();
    }
  }

  function clearSettings() {
    state.chatApiKey = "";
    state.reviewerApiKey = "";
    ui.chatApiKey.value = "";
    ui.reviewerApiKey.value = "";
    ui.settingsMessage.textContent = "Credentials cleared from this tab.";
    showToast("Credentials cleared.");
  }

  function showMobileNavigation() {
    ui.sidebar.classList.add("is-open");
    ui.mobileScrim.hidden = false;
  }

  function focusReviewPanel() {
    closeMobileNavigation();
    document.getElementById("reviewPanel").scrollIntoView({
      behavior: "smooth",
      block: "center",
    });
    ui.reviewThreadId.focus({ preventScroll: true });
  }

  ui.chatForm.addEventListener("submit", sendMessage);
  ui.messageInput.addEventListener("input", () => {
    updateCharacterCount();
    resizeMessageInput();
  });
  ui.messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ui.chatForm.requestSubmit();
    }
  });
  ui.newChatButton.addEventListener("click", startNewConversation);
  ui.copyThreadButton.addEventListener("click", copyThreadId);
  ui.settingsButton.addEventListener("click", () => openSettings());
  ui.topSettingsButton.addEventListener("click", () => openSettings());
  ui.closeSettingsButton.addEventListener("click", () => ui.settingsDialog.close());
  ui.settingsForm.addEventListener("submit", saveSettings);
  ui.clearSettingsButton.addEventListener("click", clearSettings);
  ui.reviewLookupForm.addEventListener("submit", loadReviewDetails);
  ui.approveButton.addEventListener("click", () => submitReviewDecision(true));
  ui.rejectButton.addEventListener("click", () => submitReviewDecision(false));
  ui.reviewNavButton.addEventListener("click", focusReviewPanel);
  ui.chatNavButton.addEventListener("click", () => {
    closeMobileNavigation();
    ui.messageInput.focus();
  });
  ui.mobileMenuButton.addEventListener("click", showMobileNavigation);
  ui.mobileScrim.addEventListener("click", closeMobileNavigation);
  document.querySelectorAll(".suggestion-chip").forEach((button) => {
    button.addEventListener("click", () => {
      ui.messageInput.value = button.dataset.prompt || "";
      updateCharacterCount();
      resizeMessageInput();
      ui.messageInput.focus();
    });
  });
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      startNewConversation();
    }
    if (event.key === "Escape") {
      closeMobileNavigation();
    }
  });

  updateCharacterCount();
  renderThreadList();
  renderPendingReviews();
  updateActiveThreadLabel();
  checkApiHealth();
  window.setInterval(checkApiHealth, 30000);

  if (state.currentThreadId) {
    loadConversation(state.currentThreadId);
  }
})();
