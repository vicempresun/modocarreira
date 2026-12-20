const app = document.querySelector("#app");
const ROLE_SKILLS = {
  balanced: ["passing", "creativity", "finishing", "defending", "pace"],
  playmaker: ["passing", "creativity"],
  finisher: ["finishing"],
  runner: ["pace"],
  anchor: ["defending", "passing"],
};
const ROLE_LABELS = {
  balanced: "Equilibrado",
  playmaker: "Armador",
  finisher: "Finalizador",
  runner: "Infiltrador",
  anchor: "Volante de contenção",
};
const FINANCE_METRICS = [
  ["Receita anual total", "total_revenue"],
  ["Receita recorrente do futebol", "football_revenue"],
  ["Salários anuais do elenco", "squad_wages"],
  ["Salários/encargos em contas", "audited_wages"],
  ["Dívida líquida", "net_debt"],
];
const state = {
  user: null,
  csrf: "",
  saves: [],
  clubs: [],
  catalogSeasons: [],
  selectableClubs: [],
  selectedSeasonId: "",
  standings: null,
  pickerError: "",
  screen: "auth",
  authMode: "login",
  pendingSlot: null,
  selectedSave: null,
  calendar: null,
  finance: null,
  coach: null,
  world: null,
  market: null,
  academy: null,
  retirement: null,
  retiringPlayerId: null,
  scoutingProspectId: null,
  friendlySetup: null,
  loans: null,
  loanSaving: false,
  friendlyScheduling: false,
  bTeam: null,
  bTeamSaving: false,
  marketQuery: "",
  marketSavingPlayerId: null,
  marketInterest: {},
  marketEvaluatingPlayerId: null,
  marketOfferSavingPlayerId: null,
  marketOfferResults: {},
  lineup: null,
  lineupSaving: false,
  tactics: null,
  tacticsSaving: false,
  advancing: false,
  notice: "",
};

const escapeHTML = (value) => String(value).replace(/[&<>"']/g, (character) => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
}[character]));

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body) headers["Content-Type"] = "application/json";
  if (options.method && options.method !== "GET" && state.csrf) {
    headers["X-CSRF-Token"] = state.csrf;
  }
  const response = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Algo deu errado. Tente novamente.");
  return data;
}

function showNotice(message, kind = "success") {
  state.notice = message;
  state.noticeKind = kind;
  render();
  window.setTimeout(() => {
    if (state.notice === message) {
      state.notice = "";
      render();
    }
  }, 4200);
}

function brand() {
  return `<span class="brand-mark" aria-hidden="true">MC</span>`;
}

function render() {
  if (!state.user) {
    renderAuth();
  } else if (state.screen === "picker") {
    renderClubPicker();
  } else if (state.screen === "career") {
    renderCareer();
  } else {
    renderDashboard();
  }
}

function renderAuth() {
  const registering = state.authMode === "register";
  app.innerHTML = `
    <main class="auth-layout">
      <section class="auth-story">
        <div class="brand-lockup">${brand()}<span>MODO<br>CARREIRA</span></div>
        <div class="story-copy">
          <span class="eyebrow"><span class="live-dot"></span> O jogo começa fora de campo</span>
          <h1>Um clube.<br><em>Oito histórias.</em><br>Qual é a sua?</h1>
          <p>Construa uma carreira que evolui com cada escolha. O próximo capítulo do futebol está nas suas mãos.</p>
        </div>
        <div class="story-footer"><span>01 — ESCOLHA SEU CLUBE</span><span>BRASIL · MUNDO</span></div>
        <div class="pitch-lines" aria-hidden="true"></div>
      </section>
      <section class="auth-panel">
        <div class="auth-topline"><span>SEU PRÓXIMO CAPÍTULO</span><span>01 / 03</span></div>
        <div class="auth-form-wrap">
          <span class="eyebrow muted">${registering ? "NOVO POR AQUI?" : "BEM-VINDO DE VOLTA"}</span>
          <h2>${registering ? "Comece sua carreira." : "Entre em campo."}</h2>
          <p class="form-intro">${registering ? "Crie sua conta e escolha por onde sua história começa." : "A sua próxima grande decisão está esperando."}</p>
          <form id="auth-form" class="auth-form">
            ${registering ? `<label>Como podemos te chamar?<input name="display_name" autocomplete="name" placeholder="Seu nome" required maxlength="60"></label>` : ""}
            <label>Seu e-mail<input name="email" type="email" autocomplete="email" placeholder="voce@email.com" required maxlength="254"></label>
            <label>Sua senha<input name="password" type="password" autocomplete="${registering ? "new-password" : "current-password"}" placeholder="${registering ? "Pelo menos 10 caracteres" : "Sua senha"}" required minlength="${registering ? "10" : "1"}" maxlength="128"></label>
            <button class="button button-primary auth-submit" type="submit">${registering ? "Criar minha conta" : "Entrar na minha carreira"}<span aria-hidden="true">↗</span></button>
          </form>
          <p class="auth-switch">${registering ? "Já tem uma conta?" : "Ainda não tem uma conta?"} <button type="button" class="text-button" id="toggle-auth">${registering ? "Entrar" : "Criar conta"}</button></p>
          ${state.notice ? `<div class="notice ${state.noticeKind || ""}" role="alert">${escapeHTML(state.notice)}</div>` : ""}
          <p class="privacy-note">Seus saves ficam vinculados à sua conta e guardados com segurança.</p>
        </div>
        <div class="auth-bottom"><span>PROJETO EM EVOLUÇÃO</span><span>FEITO PARA QUEM VIVE FUTEBOL</span></div>
      </section>
    </main>`;

  document.querySelector("#toggle-auth").addEventListener("click", () => {
    state.authMode = registering ? "login" : "register";
    state.notice = "";
    render();
  });
  document.querySelector("#auth-form").addEventListener("submit", submitAuth);
}

async function submitAuth(event) {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const registering = state.authMode === "register";
  const button = event.currentTarget.querySelector("button[type=submit]");
  button.disabled = true;
  button.textContent = "Só um instante...";
  try {
    const data = await request(registering ? "/api/register" : "/api/login", {
      method: "POST",
      body: JSON.stringify({
        display_name: form.get("display_name"),
        email: form.get("email"),
        password: form.get("password"),
      }),
    });
    state.user = data.user;
    state.csrf = data.csrf_token;
    state.saves = data.saves;
    state.screen = "dashboard";
    state.notice = "";
    render();
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
    render();
  }
}

function renderDashboard() {
  const occupiedSlots = new Map(state.saves.map((save) => [save.slot, save]));
  const slots = Array.from({ length: 8 }, (_, index) => {
    const slot = index + 1;
    const save = occupiedSlots.get(slot);
    if (!save) {
      return `<button class="save-slot empty-slot" data-slot="${slot}" aria-label="Criar carreira no slot ${slot}">
        <span class="slot-number">0${slot}</span><span class="empty-icon">+</span>
        <span class="empty-label">Novo save</span><span class="slot-hint">COMEÇAR UMA CARREIRA</span>
      </button>`;
    }
    const club = state.clubs.find((item) => item.id === save.club_id);
    return `<article class="save-slot filled-slot">
      <button class="save-open" data-open-slot="${save.slot}" aria-label="Abrir ${escapeHTML(save.career_name)}">
        <span class="slot-number">0${save.slot}</span>
        <span class="club-crest" style="--club-color:${escapeHTML(club?.color || "#83bd4c")}">${escapeHTML(club?.short || save.club_short || "MC")}</span>
        <span class="save-info"><strong>${escapeHTML(save.career_name)}</strong><span>${escapeHTML(club?.name || save.club_name || "Clube indisponível")}</span></span>
        <span class="save-season">TEMPORADA ${escapeHTML(save.season_start)} · DIA ${escapeHTML(save.current_day)}</span>
      </button>
      <button class="delete-save" data-delete-slot="${save.slot}" aria-label="Apagar save ${save.slot}" title="Apagar save">×</button>
    </article>`;
  }).join("");

  app.innerHTML = `
    <div class="app-shell">
      <header class="topbar">
        <a class="brand-lockup brand-link" href="/" aria-label="Modo Carreira, início">${brand()}<span>MODO<br>CARREIRA</span></a>
        <div class="topbar-meta"><span class="status-label"><span class="live-dot"></span> SUA CENTRAL DE CARREIRA</span><span class="topbar-divider"></span><span class="user-greeting">${escapeHTML(state.user.display_name)}</span><button class="text-button logout-button" id="logout">Sair <span aria-hidden="true">↗</span></button></div>
      </header>
      <main class="dashboard">
        <section class="dashboard-intro">
          <div><span class="eyebrow muted">PAINEL DO TREINADOR <span class="intro-index">/ 01</span></span><h1>Suas carreiras<span class="accent-dot">.</span></h1><p>O próximo capítulo começa com uma escolha.</p></div>
          <div class="save-counter"><span class="counter-number">${state.saves.length}<i>/08</i></span><span>SLOTS UTILIZADOS</span></div>
        </section>
        ${state.notice ? `<div class="notice ${state.noticeKind || ""}" role="status">${escapeHTML(state.notice)}</div>` : ""}
        <section class="saves-section">
          <div class="section-heading"><span>SELECIONE UM SAVE</span><span>01—08</span></div>
          <div class="save-grid">${slots}</div>
        </section>
        <section class="world-note"><span class="world-note-icon">✳</span><p><strong>Um mundo que não para.</strong> Cada decisão cria um efeito. Cada temporada escreve uma história que só poderia ser sua.</p><span class="world-note-tag">MODO CARREIRA · BR</span></section>
        <footer class="page-footer"><span>SEU CLUBE. SUA HISTÓRIA.</span><span>© MODO CARREIRA</span></footer>
      </main>
    </div>`;
  document.querySelectorAll("[data-slot]").forEach((button) => {
    button.addEventListener("click", () => startNewSave(Number(button.dataset.slot)));
  });
  document.querySelectorAll("[data-open-slot]").forEach((button) => {
    button.addEventListener("click", () => openCareer(Number(button.dataset.openSlot)));
  });
  document.querySelectorAll("[data-delete-slot]").forEach((button) => {
    button.addEventListener("click", () => deleteSave(Number(button.dataset.deleteSlot)));
  });
  document.querySelector("#logout").addEventListener("click", logout);
}

async function startNewSave(slot) {
  state.pendingSlot = slot;
  state.screen = "picker";
  state.notice = "";
  state.pickerError = "";
  state.selectedSeasonId = state.catalogSeasons[0]?.id || "";
  state.selectableClubs = state.clubs;
  if (state.selectedSeasonId) await loadSeasonClubs(state.selectedSeasonId, false);
  render();
}

function clubInitials(name) {
  return name.normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-zA-Z0-9]/g, "").slice(0, 3).toUpperCase();
}

async function loadSeasonClubs(seasonId, rerender = true) {
  state.selectedSeasonId = seasonId;
  state.pickerError = "";
  try {
    const data = await request(`/api/catalog/seasons/${encodeURIComponent(seasonId)}/clubs`);
    state.selectableClubs = data.clubs.map((club) => ({
      ...club,
      short: clubInitials(club.name),
      color: "#83bd4c",
    }));
  } catch (error) {
    state.selectableClubs = [];
    state.pickerError = error.message;
  }
  if (rerender) render();
}

function renderClubPicker() {
  const activeSeason = state.catalogSeasons.find(
    (season) => season.id === state.selectedSeasonId,
  );
  const clubs = state.selectableClubs.map((club) => `
    <button class="club-card" data-club-id="${escapeHTML(club.id)}" style="--club-color:${escapeHTML(club.color)}">
      <span class="club-crest">${escapeHTML(club.short)}</span><span class="club-card-name">${escapeHTML(club.name)}</span><span class="club-card-arrow">↗</span>
    </button>`).join("");
  const seasonSelect = state.catalogSeasons.length ? `
    <label class="season-filter">COMPETIÇÃO / TEMPORADA
      <select id="season-select">${state.catalogSeasons.map((season) => `
        <option value="${escapeHTML(season.id)}" ${season.id === state.selectedSeasonId ? "selected" : ""}>
          ${escapeHTML(season.competition)} · ${escapeHTML(season.name)}
        </option>`).join("")}</select>
    </label>` : "";
  const search = state.selectableClubs.length ? `
    <label class="club-search"><span aria-hidden="true">⌕</span>
      <input id="club-search" type="search" placeholder="Buscar clube" autocomplete="off">
    </label>` : "";
  const catalogLabel = activeSeason
    ? `${escapeHTML(activeSeason.competition)} · ${escapeHTML(activeSeason.name)}`
    : "CATÁLOGO INICIAL · CLUBES BRASILEIROS";
  const catalogCount = activeSeason
    ? `${state.selectableClubs.length} CLUBES IMPORTADOS`
    : `${state.selectableClubs.length} CLUBES · NOMES`;
  const emptyMessage = state.pickerError
    ? `<div class="catalog-disclaimer error">${escapeHTML(state.pickerError)}</div>`
    : state.selectableClubs.length
      ? ""
      : `<div class="empty-catalog">Nenhum clube disponível nesta temporada.</div>`;
  const disclaimer = activeSeason
    ? "Clubes e elencos importados são vinculados à temporada selecionada. Campos sem fonte continuam indisponíveis, sem estimativas apresentadas como fatos."
    : "Esta etapa usa nomes de clubes reais. Elencos, ratings, divisões, finanças e demais dados esportivos ainda não foram importados; nenhum número será apresentado como dado verificado.";
  app.innerHTML = `
    <div class="app-shell">
      <header class="topbar">
        <a class="brand-lockup brand-link" href="#" id="back-home">${brand()}<span>MODO<br>CARREIRA</span></a>
        <div class="topbar-meta"><span class="status-label"><span class="live-dot"></span> NOVA CARREIRA · SLOT 0${state.pendingSlot}</span><span class="topbar-divider"></span><span>${escapeHTML(state.user.display_name)}</span></div>
      </header>
      <main class="picker-page">
        <button class="back-link" id="back-to-saves"><span aria-hidden="true">←</span> VOLTAR AOS SAVES</button>
        <div class="picker-heading"><div><span class="eyebrow muted">PRIMEIRO, A ESCOLHA MAIS IMPORTANTE</span><h1>De qual lado<br>da história você fica<span class="accent-dot">?</span></h1></div><div class="picker-step">PASSO <strong>01</strong><span>/ 02</span></div></div>
        <div class="catalog-controls">${seasonSelect}${search}</div>
        <div class="catalog-label"><span>${catalogLabel}</span><span>${catalogCount}</span></div>
        <div class="club-grid">${clubs}</div>
        ${emptyMessage}
        <div class="catalog-disclaimer"><span class="disclaimer-mark">i</span><p>${disclaimer}</p></div>
      </main>
    </div>`;
  document.querySelector("#back-home").addEventListener("click", (event) => {
    event.preventDefault();
    goToDashboard();
  });
  document.querySelector("#back-to-saves").addEventListener("click", goToDashboard);
  const seasonPicker = document.querySelector("#season-select");
  if (seasonPicker) {
    seasonPicker.addEventListener("change", (event) => {
      loadSeasonClubs(event.currentTarget.value);
    });
  }
  const clubSearch = document.querySelector("#club-search");
  if (clubSearch) {
    clubSearch.addEventListener("input", (event) => {
      const query = event.currentTarget.value.trim().toLocaleLowerCase("pt-BR");
      document.querySelectorAll(".club-card").forEach((card) => {
        card.hidden = !card.querySelector(".club-card-name").textContent
          .toLocaleLowerCase("pt-BR").includes(query);
      });
    });
  }
  document.querySelectorAll("[data-club-id]").forEach((button) => {
    button.addEventListener("click", () => confirmClub(button.dataset.clubId));
  });
}

function confirmClub(clubId) {
  const club = state.selectableClubs.find((item) => item.id === clubId);
  if (!club) return;
  const activeSeason = state.catalogSeasons.find(
    (season) => season.id === state.selectedSeasonId,
  );
  const selectedCatalogSeasonId = activeSeason?.id || null;
  const defaultName = `${club.name} · Minha carreira`;
  const modal = document.createElement("div");
  modal.className = "modal-backdrop";
  modal.innerHTML = `
    <section class="career-modal" role="dialog" aria-modal="true" aria-labelledby="modal-title">
      <button class="modal-close" aria-label="Fechar">×</button>
      <span class="eyebrow muted">SLOT 0${state.pendingSlot} · SEU PONTO DE PARTIDA</span>
      <h2 id="modal-title">Vamos escrever<br>essa história.</h2>
      <p>Confirme o nome da carreira e a temporada inicial. Essas escolhas ficam registradas no seu save.</p>
      <form id="save-form">
        <label>Nome da carreira<input name="career_name" value="${escapeHTML(defaultName)}" maxlength="60" required></label>
        <label>Temporada inicial<input name="season_start" type="number" min="1900" max="2200" value="${escapeHTML(activeSeason?.start_year || 2026)}" ${activeSeason ? "readonly" : ""} required></label>
        <div class="modal-club"><span class="club-crest" style="--club-color:${escapeHTML(club.color)}">${escapeHTML(club.short)}</span><span><small>CLUBE ESCOLHIDO</small><strong>${escapeHTML(club.name)}</strong></span></div>
        <button class="button button-primary" type="submit">Criar carreira <span aria-hidden="true">↗</span></button>
      </form>
      <div class="modal-error" role="alert"></div>
    </section>`;
  document.body.append(modal);
  modal.querySelector(".modal-close").addEventListener("click", () => modal.remove());
  modal.addEventListener("click", (event) => {
    if (event.target === modal) modal.remove();
  });
  modal.querySelector("#save-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const submit = event.currentTarget.querySelector("button[type=submit]");
    submit.disabled = true;
    submit.textContent = "Criando sua carreira...";
    try {
      await request("/api/saves", {
        method: "POST",
        body: JSON.stringify({
          slot: state.pendingSlot,
          club_id: clubId,
          catalog_season_id: selectedCatalogSeasonId,
          career_name: form.get("career_name"),
          season_start: Number(form.get("season_start")),
        }),
      });
      modal.remove();
      await refreshSession();
      state.screen = "dashboard";
      showNotice(`${club.name} está pronto. Sua carreira começou!`);
    } catch (error) {
      modal.querySelector(".modal-error").textContent = error.message;
      submit.disabled = false;
      submit.innerHTML = 'Criar carreira <span aria-hidden="true">↗</span>';
    }
  });
  modal.querySelector('input[name="career_name"]').focus();
}

async function openCareer(slot) {
  state.selectedSave = state.saves.find((save) => save.slot === slot);
  if (!state.selectedSave) return;
  state.calendar = null;
  state.standings = null;
  state.finance = null;
  state.coach = null;
  state.world = null;
  state.market = null;
  state.academy = null;
  state.scoutingProspectId = null;
  state.friendlySetup = null;
  state.loans = null;
  state.loanSaving = false;
  state.friendlyScheduling = false;
  state.bTeam = null;
  state.bTeamSaving = false;
  state.marketQuery = "";
  state.marketSavingPlayerId = null;
  state.marketInterest = {};
  state.marketEvaluatingPlayerId = null;
  state.marketOfferSavingPlayerId = null;
  state.marketOfferResults = {};
  state.retirement = null;
  state.retiringPlayerId = null;
  state.lineup = null;
  state.lineupSaving = false;
  state.tactics = null;
  state.tacticsSaving = false;
  state.advancing = false;
  state.screen = "career";
  render();
  try {
    const [calendarData, standingsData, financeData, coachData, worldData, marketData, academyData, retirementData, friendlyData, bTeamData, lineupData, tacticsData, loansData] = await Promise.all([
      request(`/api/saves/${slot}/calendar`),
      request(`/api/saves/${slot}/standings`),
      request(`/api/saves/${slot}/finance`),
      request(`/api/saves/${slot}/coach`),
      request(`/api/saves/${slot}/world`),
      request(`/api/saves/${slot}/market`),
      request(`/api/saves/${slot}/academy`),
      request(`/api/saves/${slot}/retirement`),
      request(`/api/saves/${slot}/friendlies`),
      request(`/api/saves/${slot}/b-team`),
      request(`/api/saves/${slot}/lineup`),
      request(`/api/saves/${slot}/tactics`),
      request(`/api/saves/${slot}/loans`),
    ]);
    state.calendar = calendarData.calendar;
    state.standings = standingsData.standings;
    state.finance = financeData.finance;
    state.coach = coachData.coach;
    state.world = worldData.world;
    state.market = marketData.market;
    state.academy = academyData.academy;
    state.retirement = retirementData.retirement;
    state.friendlySetup = friendlyData.friendlies;
    state.bTeam = bTeamData.b_team;
    state.lineup = lineupData.lineup;
    state.tactics = tacticsData.tactics;
    state.loans = loansData.loans;
    render();
  } catch (error) {
    showNotice(error.message, "error");
  }
}

async function searchMarket(event) {
  event.preventDefault();
  if (!state.selectedSave || !state.market?.available) return;
  const form = new FormData(event.currentTarget);
  state.marketQuery = String(form.get("query") || "").trim();
  try {
    const query = encodeURIComponent(state.marketQuery);
    const data = await request(
      `/api/saves/${state.selectedSave.slot}/market?q=${query}`,
    );
    state.market = data.market;
    render();
  } catch (error) {
    showNotice(error.message, "error");
  }
}

async function toggleMarketTarget(playerId) {
  if (!state.selectedSave || !state.market || !playerId) return;
  const isShortlisted = state.market.shortlist_ids.includes(playerId);
  state.marketSavingPlayerId = playerId;
  render();
  try {
    const slot = state.selectedSave.slot;
    const previousValues = new Map(
      state.market.shortlist.map((player) => [
        player.player_id,
        player.simulated_market_value,
      ]),
    );
    const response = isShortlisted
      ? await request(
        `/api/saves/${slot}/market/shortlist/${encodeURIComponent(playerId)}`,
        { method: "DELETE" },
      )
      : await request(`/api/saves/${slot}/market/shortlist`, {
        method: "POST",
        body: JSON.stringify({ player_id: playerId }),
      });
    state.market.shortlist_ids = response.shortlist_ids;
    state.market.shortlist = response.shortlist.map((player) => ({
      ...player,
      simulated_market_value:
        player.simulated_market_value
        || state.market.players.find(
          (candidate) => candidate.player_id === player.player_id,
        )?.simulated_market_value
        || previousValues.get(player.player_id),
    }));
    state.marketSavingPlayerId = null;
    render();
  } catch (error) {
    state.marketSavingPlayerId = null;
    showNotice(error.message, "error");
  }
}

async function evaluateMarketInterest(playerId) {
  if (!state.selectedSave || !playerId) return;
  state.marketEvaluatingPlayerId = playerId;
  render();
  try {
    const slot = state.selectedSave.slot;
    const query = encodeURIComponent(playerId);
    const response = await request(
      `/api/saves/${slot}/market/interest?player_id=${query}`,
    );
    state.marketInterest[playerId] = response.interest;
    state.marketEvaluatingPlayerId = null;
    render();
  } catch (error) {
    state.marketEvaluatingPlayerId = null;
    showNotice(error.message, "error");
  }
}

async function submitMarketOffer(playerId, form) {
  if (!state.selectedSave || !playerId || state.marketOfferSavingPlayerId) return;
  const formData = new FormData(form);
  const offeredPlayerId = String(formData.get("offered_player_id") || "");
  const cashOffer = Number(formData.get("cash_offer_millions") || 0);
  state.marketOfferSavingPlayerId = playerId;
  render();
  try {
    const slot = state.selectedSave.slot;
    const response = await request(`/api/saves/${slot}/market/proposals`, {
      method: "POST",
      body: JSON.stringify({
        target_player_id: playerId,
        offered_player_id: offeredPlayerId || null,
        cash_offer_millions: cashOffer,
        idempotency_key: crypto.randomUUID(),
      }),
    });
    const proposal = response.proposal;
    state.marketOfferResults[playerId] = proposal;
    if (proposal.status === "ACCEPTED") {
      const query = encodeURIComponent(state.marketQuery);
      const [marketData, lineupData, calendarData] = await Promise.all([
        request(`/api/saves/${slot}/market?q=${query}`),
        request(`/api/saves/${slot}/lineup`),
        request(`/api/saves/${slot}/calendar`),
      ]);
      state.market = marketData.market;
      state.lineup = lineupData.lineup;
      state.calendar = calendarData.calendar;
    }
    state.marketOfferSavingPlayerId = null;
    state.notice = proposal.status === "ACCEPTED"
      ? "Proposta aceita; elencos atualizados. A parcela em dinheiro é apenas estimada."
      : proposal.status === "PLAYER_DECLINED"
        ? "O clube aceitou o pacote, mas o atleta não demonstrou interesse suficiente."
        : "Proposta recusada pelo clube vendedor.";
    render();
  } catch (error) {
    state.marketOfferSavingPlayerId = null;
    showNotice(error.message, "error");
  }
}

async function scoutYouthProspect(prospectId) {
  if (!state.selectedSave || !prospectId || state.scoutingProspectId) return;
  state.scoutingProspectId = prospectId;
  render();
  try {
    const response = await request(
      `/api/saves/${state.selectedSave.slot}/academy/scout`,
      {
        method: "POST",
        body: JSON.stringify({ prospect_id: prospectId }),
      },
    );
    state.academy = response.academy;
    state.notice = "Observação iniciada; o relatório ficará pronto em 14 dias.";
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.scoutingProspectId = null;
    render();
  }
}

async function retirePlayer(playerId) {
  if (
    !state.selectedSave
    || !playerId
    || state.retiringPlayerId
    || !window.confirm("A aposentadoria é definitiva nesta carreira. Confirmar?")
  ) return;
  const slot = state.selectedSave.slot;
  state.retiringPlayerId = playerId;
  render();
  try {
    const response = await request(`/api/saves/${slot}/retirement`, {
      method: "POST",
      body: JSON.stringify({ player_id: playerId }),
    });
    const [calendarData, retirementData, lineupData, bTeamData, friendlyData] = await Promise.all([
      request(`/api/saves/${slot}/calendar`),
      request(`/api/saves/${slot}/retirement`),
      request(`/api/saves/${slot}/lineup`),
      request(`/api/saves/${slot}/b-team`),
      request(`/api/saves/${slot}/friendlies`),
    ]);
    state.calendar = calendarData.calendar;
    state.retirement = retirementData.retirement;
    state.lineup = lineupData.lineup;
    state.bTeam = bTeamData.b_team;
    state.friendlySetup = friendlyData.friendlies;
    const reaction = response.retirement.fan_reaction.toLowerCase();
    state.notice = `Aposentadoria registrada. Reação simulada da torcida: ${reaction}.`;
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.retiringPlayerId = null;
    render();
  }
}

async function scheduleFriendly(event) {
  event.preventDefault();
  if (!state.selectedSave || state.friendlyScheduling) return;
  const form = new FormData(event.currentTarget);
  const attendanceValue = String(form.get("expected_attendance") || "").trim();
  const ticketValue = String(form.get("average_ticket_price") || "").trim();
  if (Boolean(attendanceValue) !== Boolean(ticketValue)) {
    showNotice("Para estimar a renda, informe público e ingresso médio juntos.", "error");
    return;
  }
  const body = {
    opponent_id: String(form.get("opponent_id") || ""),
    team_type: String(form.get("team_type") || "A"),
    date: String(form.get("date") || ""),
    idempotency_key: crypto.randomUUID(),
  };
  if (attendanceValue) {
    body.expected_attendance = Number(attendanceValue);
    body.average_ticket_price = Number(ticketValue);
  }
  state.friendlyScheduling = true;
  render();
  try {
    const slot = state.selectedSave.slot;
    await request(`/api/saves/${slot}/friendlies`, {
      method: "POST",
      body: JSON.stringify(body),
    });
    const [calendarData, friendlyData] = await Promise.all([
      request(`/api/saves/${slot}/calendar`),
      request(`/api/saves/${slot}/friendlies`),
    ]);
    state.calendar = calendarData.calendar;
    state.friendlySetup = friendlyData.friendlies;
    state.notice = "Amistoso agendado; o resultado e o ritmo serão simulados na data.";
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.friendlyScheduling = false;
    render();
  }
}

async function schedulePlayerLoan(event) {
  event.preventDefault();
  if (!state.selectedSave || state.loanSaving) return;
  const form = new FormData(event.currentTarget);
  state.loanSaving = true;
  render();
  try {
    const slot = state.selectedSave.slot;
    await request(`/api/saves/${slot}/loans`, {
      method: "POST",
      body: JSON.stringify({
        player_id: String(form.get("player_id") || ""),
        destination_club_id: String(form.get("destination_club_id") || ""),
        end_date: String(form.get("end_date") || ""),
      }),
    });
    await openCareer(slot);
    showNotice("Empréstimo registrado sem taxa ou efeito financeiro.");
  } catch (error) {
    state.loanSaving = false;
    showNotice(error.message, "error");
  }
}

async function decidePlayerLoan(playerId, decision) {
  if (!state.selectedSave || state.loanSaving) return;
  const slot = state.selectedSave.slot;
  state.loanSaving = true;
  render();
  try {
    await request(`/api/saves/${slot}/loans/decision`, {
      method: "POST",
      body: JSON.stringify({ player_id: playerId, decision }),
    });
    await openCareer(slot);
    showNotice("Decisão do empréstimo registrada.");
  } catch (error) {
    state.loanSaving = false;
    showNotice(error.message, "error");
  }
}

function formatCareerDate(value) {
  const [year, month, day] = value.split("-").map(Number);
  return new Intl.DateTimeFormat("pt-BR", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(year, month - 1, day)));
}

function addCareerDays(value, days) {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1, day + days))
    .toISOString()
    .slice(0, 10);
}

function formatMarketContract(player) {
  if (!player.contract_start_date && !player.contract_end_date) {
    return "Prazo contratual não disponível";
  }
  const start = player.contract_start_date
    ? formatCareerDate(player.contract_start_date)
    : "não informado";
  const end = player.contract_end_date
    ? formatCareerDate(player.contract_end_date)
    : "não informado";
  return `Contrato: início ${start}; término ${end}`;
}

function formatFinanceValue(metric) {
  if (!metric || typeof metric.value !== "number" || !metric.currency) {
    return "Não publicado";
  }
  return new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency: metric.currency,
    maximumFractionDigits: 0,
  }).format(metric.value);
}

function formatPrizeEstimate(prize) {
  if (!prize || typeof prize.amount !== "number" || !prize.currency) {
    return "—";
  }
  return new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency: prize.currency,
    maximumFractionDigits: 0,
  }).format(prize.amount);
}

function confidenceLabel(confidence) {
  return ({
    audited: "Auditado",
    reported: "Reportado",
    estimated: "Estimado",
    modeled: "Modelado",
    pending: "Pendente",
  })[confidence] || "Sem classificação";
}

function eventLabel(event) {
  if (event.event_type === "FINANCE_DUE") {
    return "Registro antigo de finanças simuladas";
  }
  if (
    event.event_type === "MATCH_RESULT"
    && Number.isInteger(event.payload?.home_goals)
    && Number.isInteger(event.payload?.away_goals)
  ) {
    return `${event.payload.title || "Partida"} ${event.payload.home_goals}–${event.payload.away_goals}`;
  }
  const labels = {
    DAY_PROCESSED: "Dia simulado",
    FIXTURE: "Partida",
    MATCH_RESULT: "Resultado final",
    COMPETITION_PRIZE_ESTIMATE: "Premiação estimada",
    SEASON_AWARDS: "Premiações individuais",
    TRAINING: "Treino",
    PLAYER_RETIRED: "Atleta se aposenta",
    COACH_APPOINTED: "Mudança de treinador (registro anterior)",
    AI_COACH_REPLACED: "Clube da IA troca o treinador",
    AI_COACH_MOVED: "Treinador da IA muda de clube",
    WORLD_NEWS: "Notícia do mundo da carreira",
    WORLD_SWAP: "Troca de jogadores da IA",
    PLAYER_LOANED: "Empréstimo de jogador",
    LOAN_DECISION: "Decisão sobre empréstimo",
    TRANSFER_PROPOSAL: "Proposta de contratação",
  };
  return event.payload?.title || labels[event.event_type] || event.event_type.replaceAll("_", " ");
}

function coachEventSummary(event) {
  const report = event.event_type === "MATCH_RESULT"
    ? event.payload?.post_match_report
    : null;
  const reportSummary = report?.summary || "";
  if (event.event_type === "COMPETITION_PRIZE_ESTIMATE") {
    const prize = formatPrizeEstimate(event.payload?.prize);
    return `${event.payload?.finish_position}º lugar · ${prize}; estimativa de gameplay, não creditada ao caixa.`;
  }
  if (event.event_type === "AI_COACH_REPLACED") {
    const clubName = state.clubs.find((club) => club.id === event.payload?.club_id)
      ?.name || event.payload?.club_id || "Clube da IA";
    return `${clubName}: sequência de cinco derrotas e retrospecto geral negativo; decisão automática simulada, sem custo/contrato inventado.`;
  }
  if (event.event_type === "COACH_APPOINTED") {
    return "Registro legado de nomeação; perfis atuais da sua equipe não são simulados.";
  }
  if (event.event_type === "AI_COACH_MOVED") {
    return `${event.payload?.from_club_name || "Clube de origem"} → ${event.payload?.to_club_name || "novo clube"}; movimentação simulada da IA.`;
  }
  if (event.event_type === "WORLD_TRANSFER") {
    return `Mudança entre elencos simulada; eventual taxa é estimada e não é creditada a nenhum caixa.`;
  }
  if (event.event_type === "WORLD_SWAP") {
    const players = event.payload?.players || [];
    const playerMoves = players.map((player) => (
      `${player.player_name}: ${player.from_club_name} → ${player.to_club_name}`
    )).join("; ");
    const balance = formatMillions(Number(
      event.payload?.estimated_balance_millions || 0,
    ));
    return `${playerMoves || "Troca entre clubes da IA"}; equilíbrio estimado R$ ${balance} mi, sem efeito no caixa.`;
  }
  if (event.event_type === "TRANSFER_PROPOSAL") {
    const proposal = event.payload || {};
    const status = proposal.status === "ACCEPTED"
      ? "aceita"
      : proposal.status === "PLAYER_DECLINED"
        ? "recusada pelo atleta"
        : "recusada pelo clube";
    const outgoing = proposal.offered_player_name
      ? ` + ${proposal.offered_player_name}`
      : "";
    return `Proposta ${status} por ${proposal.target_player_name}${outgoing}; pacote estimado R$ ${formatMillions(Number(proposal.package_value_millions || 0))} mi. ${proposal.cash_effect ? "Efeito financeiro registrado." : "Sem débito no caixa."}`;
  }
  const coaches = event.payload?.coaches_used;
  if (event.event_type !== "MATCH_RESULT") return reportSummary;
  if (!coaches) return reportSummary;
  const describe = (side, clubId) => {
    const coach = coaches[side];
    const clubName = state.clubs.find((club) => club.id === clubId)?.name
      || clubId
      || side;
    if (coach?.origin === "USER_CONTROLLED") {
      return `${clubName}: você controla a equipe; sem modificador de staff.`;
    }
    if (!coach?.skills) return "";
    return `${clubName}: tática ${coach.skills.tactical}, ataque ${coach.skills.attacking}, preparação ${coach.skills.conditioning}`;
  };
  const home = describe("home", event.payload.home_club_id);
  const away = describe("away", event.payload.away_club_id);
  const weatherLabels = {
    CLEAR: "céu aberto",
    RAIN: "chuva",
    WIND: "vento",
    HEAT: "calor",
  };
  const pitchLabels = {
    GOOD: "bom",
    UNEVEN: "irregular",
    HEAVY: "pesado",
  };
  const conditions = event.payload.conditions;
  const conditionSummary = conditions
    ? `Condição simulada: ${weatherLabels[conditions.weather] || conditions.weather}; gramado ${pitchLabels[conditions.pitch] || conditions.pitch}.`
    : "";
  const revenue = event.payload.revenue_estimate;
  const revenueSummary = revenue?.origin === "USER_ESTIMATE"
    ? `Renda bruta estimada pelo usuário: R$ ${Number(revenue.amount_brl).toLocaleString("pt-BR")}; não creditada ao caixa.`
    : "";
  const penaltySummary = (event.payload.penalty_events || [])
    .map((penalty) => {
      const clubName = state.clubs.find((club) => club.id === penalty.club_id)
        ?.name || penalty.club_id || "Equipe";
      return `Pênalti para ${clubName} aos ${penalty.minute}′: ${penalty.converted ? "convertido" : "defendido/perdido"}.`;
    })
    .join(" ");
  return [
    `Treinadores simulados — ${home}; ${away}. Impacto não calibrado.`,
    reportSummary,
    conditionSummary,
    revenueSummary,
    penaltySummary,
  ].filter(Boolean).join(" ");
}

function renderMatchReport(event) {
  const report = event.payload?.post_match_report;
  if (event.event_type !== "MATCH_RESULT" || !report?.teams) return "";
  const labels = {
    left: "esquerda",
    center: "centro",
    right: "direita",
  };
  const teamRows = Object.values(report.teams).map((team) => {
    const standouts = (team.standouts || [])
      .map((player) => `${player.name} (${player.rating})`)
      .join(", ") || "sem destaque individual";
    const difficulties = (team.difficulties || [])
      .map((player) => `${player.name} (${player.rating})`)
      .join(", ") || "sem dados individuais";
    const sector = team.vulnerable_sector
      ? `${labels[team.vulnerable_sector] || team.vulnerable_sector} (${team.defensive_sector_shots_allowed[team.vulnerable_sector]} chutes)`
      : "não identificado";
    return `<section class="match-report-team">
      <strong>${escapeHTML(team.club_name)}</strong>
      <span>Posse ${escapeHTML(team.possession_pct)}% · Finalizações ${escapeHTML(team.shots)} (${escapeHTML(team.shots_on_target)} no alvo) · xG ${escapeHTML(team.xg)}</span>
      <span>Chances claras: ${escapeHTML(team.clear_chances_created)} criadas, ${escapeHTML(team.clear_chances_missed)} desperdiçadas · Defesa: ${escapeHTML(team.shots_allowed)} finalizações e xG ${escapeHTML(team.xg_allowed)} cedidos; setor mais explorado: ${escapeHTML(sector)}.</span>
      <span>Eficiência ${escapeHTML(team.strategy.style)} / ${escapeHTML(team.strategy.formation)}: ${escapeHTML(team.strategy.shots_per_possession)} finalizações por posse, ${escapeHTML(team.strategy.xg_per_shot)} xG por finalização.</span>
      <span>Destaques: ${escapeHTML(standouts)}. Dificuldades: ${escapeHTML(difficulties)}.</span>
    </section>`;
  }).join("");
  return `<details class="match-report">
    <summary>Análise pós-jogo · comissão técnica</summary>
    <p>${escapeHTML(report.summary)}</p>
    ${teamRows}
    <small>${escapeHTML(report.clear_chance_definition)} Estatísticas geradas pela partida simulada; modelo não calibrado.</small>
  </details>`;
}

function awardCategoryLabel(category) {
  return ({
    BEST_PLAYER: "Melhor jogador",
    BEST_GOALKEEPER: "Melhor goleiro",
    BEST_DEFENDER: "Melhor defensor",
    BEST_MIDFIELDER: "Melhor meio-campista",
    BEST_ATTACKER: "Melhor atacante",
    BREAKTHROUGH_PLAYER: "Revelação",
    TOP_SCORER: "Artilheiro",
    ASSIST_LEADER: "Líder de assistências",
    TEAM_OF_SEASON: "Seleção da temporada",
    BEST_COACH: "Melhor treinador",
  })[category] || category.replaceAll("_", " ");
}

function formatMillions(value) {
  return new Intl.NumberFormat("pt-BR", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(value);
}

function formatSimulatedMarketValue(value) {
  if (!value || typeof value.market_value_millions !== "number") return "";
  const amount = formatMillions(value.market_value_millions);
  const change = Number(value.change_percent) || 0;
  const trend = `${change > 0 ? "+" : ""}${change.toFixed(1)}%`;
  return `Valor estimado: R$ ${amount} mi · ${trend} desde o início`;
}

function renderCareer() {
  const save = state.selectedSave;
  const calendar = state.calendar || {
    current_day: save.current_day,
    current_date: save.current_date || `${save.season_start}-01-01`,
    upcoming_events: [],
    recent_events: [],
    player_conditions: [],
  };
  const club = state.clubs.find((item) => item.id === save.club_id);
  const clubName = club?.name || save.club_name || "Clube";
  const clubShort = club?.short || save.club_short || "MC";
  const standings = state.standings;
  const movementClass = (row) => row.movement === "PROMOTED"
    ? "standings-promoted"
    : row.movement === "RELEGATED"
      ? "standings-relegated"
      : row.movement === "PHASE_2"
        ? "standings-phase"
      : "";
  const standingsRows = (standings?.table || []).map((row) => `
    <tr class="${[
      row.club_id === save.club_id ? "standings-user-club" : "",
      movementClass(row),
    ].filter(Boolean).join(" ")}">
      <td>${escapeHTML(row.position)}</td>
      <th scope="row">${escapeHTML(row.club_name)}</th>
      <td>${escapeHTML(row.played)}</td>
      <td>${escapeHTML(row.wins)}</td>
      <td>${escapeHTML(row.draws)}</td>
      <td>${escapeHTML(row.losses)}</td>
      <td>${escapeHTML(row.goals_for)}</td>
      <td>${escapeHTML(row.goals_against)}</td>
      <td>${escapeHTML(row.goal_difference)}</td>
      <td><strong>${escapeHTML(row.points)}</strong></td>
      <td>${escapeHTML(formatPrizeEstimate(row.estimated_prize))}</td>
      <td>${escapeHTML((row.qualification_projection || [])
        .map((path) => `${path.competition} · ${path.entry_stage}`)
        .join(" / ") || "—")}</td>
    </tr>`).join("");
  const qualificationPaths = (standings?.qualification_paths || []).map((path) => `
    <li><strong>${escapeHTML(path.competition)}</strong> · ${escapeHTML(path.edition_year)} · entrada: ${escapeHTML(path.entry_stage)}</li>`).join("");
  const competitionOutcome = standings?.competition_complete && standings.champion
    ? `<div class="competition-outcome">
        <strong>CAMPEÃO SIMULADO · ${escapeHTML(standings.champion.club_name)}</strong>
        ${qualificationPaths
          ? `<p>Vagas previstas pelo modelo:</p><ul>${qualificationPaths}</ul>`
          : ""}
      </div>`
    : "";
  const movementSummary = standings?.movement?.available
    ? `<div class="competition-outcome">
        ${standings.movement.phase_advance
          ? `<p><strong>Classificados para ${escapeHTML(standings.movement.phase_advance.destination)}:</strong> ${standings.movement.phase_advance.clubs.map((item) => escapeHTML(item.club_name)).join(", ")}</p>`
          : ""}
        ${standings.movement.promotion
          ? `<p><strong>Acesso para ${escapeHTML(standings.movement.promotion.destination)}:</strong> ${standings.movement.promotion.clubs.map((item) => escapeHTML(item.club_name)).join(", ")}</p>`
          : ""}
        ${standings.movement.quadrangular?.available
          ? standings.movement.quadrangular.groups.map((group) => `
            <p><strong>Quadrangular ${escapeHTML(group.group)} · ${escapeHTML(group.played_matches)} / ${escapeHTML(group.fixtures_total)} jogos:</strong>
              ${group.table.map((row) => `${escapeHTML(row.position)}º ${escapeHTML(row.club_name)} (${escapeHTML(row.points)} pts)`).join(" · ")}
            </p>`).join("")
          : ""}
        <p><strong>Rebaixamento para ${escapeHTML(standings.movement.relegation.destination)}:</strong> ${standings.movement.relegation.clubs.map((item) => escapeHTML(item.club_name)).join(", ")}</p>
        <small>Zonas calculadas pela classificação simulada; a transição de temporada ainda não é aplicada.</small>
        <small>${escapeHTML(standings.movement.rules_note || "")}</small>
      </div>`
    : "";
  const divisionOverviewRows = (standings?.division_overview || []).map((item) => {
    const movement = item.movement || {};
    const zones = [];
    if (movement.available) {
      if (movement.phase_advance) {
        zones.push(
          `quadrangulares: ${movement.phase_advance.clubs.map((club) => escapeHTML(club.club_name)).join(", ")}`,
        );
      }
      if (movement.promotion) {
        zones.push(
          `acesso: ${movement.promotion.clubs.map((club) => escapeHTML(club.club_name)).join(", ")}`,
        );
      }
      if (movement.quadrangular?.available) {
        zones.push(
          `quadrangulares: ${escapeHTML(movement.quadrangular.played_matches)} / ${escapeHTML(movement.quadrangular.fixtures_total)} jogos`,
        );
      }
      if (movement.relegation) {
        zones.push(
          `rebaixamento: ${movement.relegation.clubs.map((club) => escapeHTML(club.club_name)).join(", ")}`,
        );
      }
    }
    const detail = movement.available
      ? zones.join(" · ")
      : escapeHTML(movement.reason || "Classificação indisponível.");
    return `<article class="division-overview-row">
      <strong>Série ${escapeHTML(item.division)}</strong>
      <span>${escapeHTML(item.played_matches)} / ${escapeHTML(item.fixtures_total)} jogos</span>
      <small>${detail}${movement.rules_note
    ? `<br>${escapeHTML(movement.rules_note)}`
    : ""}</small>
    </article>`;
  }).join("");
  const divisionOverview = divisionOverviewRows
    ? `<section class="division-overview">
        <div class="section-heading"><span>MOVIMENTO ENTRE DIVISÕES · SÉRIES A–C</span></div>
        ${divisionOverviewRows}
        <p class="standings-note">As partidas das divisões importadas no mesmo ano são simuladas no mesmo save. Acesso, rebaixamento e quadrangulares são mostrados a partir dos resultados disponíveis; a transição para a temporada seguinte ainda não é aplicada.</p>
      </section>`
    : "";
  const standingsPanel = standings?.available
    ? `<section class="standings-panel">
        <div class="section-heading"><span>CLASSIFICAÇÃO · ${escapeHTML(standings.competition)}</span><span>${escapeHTML(standings.played_matches)} JOGOS SIMULADOS</span></div>
        <p class="standings-note">${escapeHTML(standings.season_name)} · Tabela da carreira. Desempates provisórios por pontos, vitórias, saldo e gols; ainda não equivalem aos critérios oficiais da competição.</p>
        <div class="standings-scroll"><table>
          <thead><tr><th scope="col">#</th><th scope="col">CLUBE</th><th scope="col">J</th><th scope="col">V</th><th scope="col">E</th><th scope="col">D</th><th scope="col">GP</th><th scope="col">GC</th><th scope="col">SG</th><th scope="col">PTS</th><th scope="col">PRÊMIO EST.</th><th scope="col">PROJEÇÃO DE VAGA</th></tr></thead>
          <tbody>${standingsRows}</tbody>
        </table></div>
        ${competitionOutcome}
        ${movementSummary}
        ${divisionOverview}
        <p class="standings-note">Prêmios e vagas são estimativas de gameplay, não valores oficiais nem pagamentos confirmados. Os prêmios usam referência de 2025, ajuste anual modelado de 2,5% e moeda própria; as vagas dependem do regulamento da edição e podem mudar com títulos de copas. A posição é provisória até a temporada terminar. Resultados e tabela são simulados.</p>
      </section>`
    : standings
      ? `<section class="standings-panel"><p class="calendar-empty">${escapeHTML(standings.reason || "Classificação indisponível.")}</p></section>`
      : `<section class="standings-panel"><p class="calendar-empty">Carregando classificação…</p></section>`;
  const awardRows = (calendar.individual_awards || []).map((award) => {
    const stats = award.stats || {};
    let details;
    if (award.category === "TEAM_OF_SEASON") {
      const players = Array.isArray(stats.players) ? stats.players : [];
      details = `<small>${players.map((player) => (
        `${escapeHTML(player.name)} · ${escapeHTML(player.position)} · nota ${escapeHTML(player.average_rating)}`
      )).join(" | ")}</small>`;
    } else if (award.category === "BEST_COACH") {
      details = `<small>${escapeHTML(stats.wins)}V · ${escapeHTML(stats.draws)}E · ${escapeHTML(stats.losses)}D · ${escapeHTML(stats.points_per_match)} pontos/jogo</small>`;
    } else {
      details = `<small>${escapeHTML(stats.goals)} gols · ${escapeHTML(stats.assists)} assistências · nota média ${escapeHTML(stats.average_rating)}</small>`;
    }
    return `
      <article class="award-row">
        <strong>${escapeHTML(awardCategoryLabel(award.category))}</strong>
        <span>${escapeHTML(award.winner_name)} · ${escapeHTML(award.competition)}</span>
        ${details}
      </article>`;
  }).join("");
  const awardsPanel = `<section class="awards-panel">
    <div class="section-heading"><span>PRÊMIOS INDIVIDUAIS · HISTÓRICO</span><span>${(calendar.individual_awards || []).length} REGISTRADOS</span></div>
    ${awardRows || `<p class="calendar-empty">As premiações estatísticas aparecem após o encerramento simulado de cada competição.</p>`}
    <p class="standings-note">Vencedores calculados com gols, assistências, minutos, notas simuladas e posição importada quando disponível. Premiações não oficiais.</p>
  </section>`;
  const upcomingEvents = calendar.upcoming_events.map((event) => `
    <article class="calendar-event">
      <time datetime="${escapeHTML(event.due_date)}">${escapeHTML(formatCareerDate(event.due_date))}</time>
      <div><strong>${escapeHTML(eventLabel(event))}</strong><span>${escapeHTML(event.payload?.description || "Evento agendado")}</span></div>
    </article>`).join("");
  const recentEvents = calendar.recent_events.slice(-8).reverse().map((event) => `
    <article class="timeline-event">
      <span class="timeline-marker" aria-hidden="true"></span>
      <div><strong>${escapeHTML(eventLabel(event))}</strong><time datetime="${escapeHTML(event.occurred_at)}">${escapeHTML(formatCareerDate(event.occurred_at.slice(0, 10)))}</time>${coachEventSummary(event) ? `<small>${escapeHTML(coachEventSummary(event))}</small>` : ""}${renderMatchReport(event)}</div>
    </article>`).join("");
  const finance = state.finance;
  const financialMetrics = FINANCE_METRICS.map(([label, key]) => {
    const metric = finance?.metrics?.[key];
    const dateLabel = metric?.as_of
      ? `Referência: ${formatCareerDate(metric.as_of)}`
      : "Data não informada";
    const sourceLink = metric?.source_url
      ? `<a href="${escapeHTML(metric.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHTML(metric.source)} ↗</a>`
      : `<span>Fonte do campo não publicada</span>`;
    return `<article class="finance-metric">
      <small>${escapeHTML(label)}</small>
      <strong>${escapeHTML(formatFinanceValue(metric))}</strong>
      <span>${escapeHTML(confidenceLabel(metric?.confidence))} · ${escapeHTML(dateLabel)}</span>
      <details class="finance-citation"><summary>Fonte e notas</summary>
        <p>${sourceLink}</p>
        ${metric?.notes ? `<p>${escapeHTML(metric.notes)}</p>` : ""}
      </details>
    </article>`;
  }).join("");
  const financePanel = finance
    ? `<section class="finance-panel">
        <div class="section-heading"><span>FINANÇAS DO CLUBE</span><span>${finance.available ? `FONTE · ${escapeHTML(finance.source.generated)}${finance.source.last_checked ? ` · CONSULTA ${escapeHTML(finance.source.last_checked.slice(0, 10))}` : ""}` : "SEM PERFIL FINANCEIRO"}</span></div>
        ${finance.available ? `<p class="finance-club-link"><a href="${escapeHTML(finance.club_page_url)}" target="_blank" rel="noopener noreferrer">Dados de ${escapeHTML(finance.club_name)} por Footy Cap ↗</a></p>` : `<p class="finance-unavailable">${escapeHTML(finance.reason)}</p>`}
        <div class="finance-summary">${financialMetrics}</div>
        <p class="finance-disclaimer">Caixa disponível e orçamento não foram publicados. Receita anual, folha estimada e dívida são medidas distintas; não são convertidas em caixa. Valores preservam moeda, data, confiança e fonte original.</p>
        <p class="finance-attribution"><a href="${escapeHTML(finance.source.feed_url)}" target="_blank" rel="noopener noreferrer">Dados: Footy Cap</a> · ${escapeHTML(finance.source.coverage)} · ${escapeHTML(finance.source.coverage_note)}</p>
      </section>`
    : `<section class="finance-panel"><p class="calendar-empty">Carregando finanças da carreira…</p></section>`;
  const coach = state.coach;
  const isUserManager = coach?.origin === "USER_CONTROLLED";
  const coachSkills = [
    ["Tática", coach?.skills?.tactical],
    ["Ataque", coach?.skills?.attacking],
    ["Preparação física", coach?.skills?.conditioning],
  ];
  const coachRecord = coach?.record || { wins: 0, draws: 0, losses: 0 };
  const coachPanel = isUserManager
    ? `<section class="coach-panel">
        <div class="section-heading"><span>SEU PAPEL</span><span>VOCÊ NO COMANDO</span></div>
        <p>Você é o técnico deste clube. Escalação e tática refletem suas decisões; não há treinador simulado ou bônus de staff aplicado à sua equipe. Os treinadores simulados pertencem aos clubes da IA.</p>
      </section>`
    : coach
      ? `<section class="coach-panel">
        <div class="section-heading"><span>COMISSÃO TÉCNICA</span><span>PERFIL SIMULADO</span></div>
        <p>Perfis simulados, sem equivalência a treinadores reais. Experiência pode desenvolver competências em marcos de partidas; reputação é um indicador separado, influenciado pelos resultados. Efeitos e progressão não calibrados. Custos e contratos de staff indisponíveis.</p>
        <div class="coach-record"><span>Experiência: ${escapeHTML(coach.experience)} partidas</span><span>Reputação simulada: ${escapeHTML(coach.reputation)}/100</span></div>
        <div class="coach-summary">
          ${coachSkills.map(([label, value]) => `<div><span>${escapeHTML(label)}</span><strong>${escapeHTML(value)}/100</strong></div>`).join("")}
        </div>
        <div class="coach-record"><span>${escapeHTML(coach.matches_managed)} partidas acompanhadas</span><span>${escapeHTML(coachRecord.wins)}V · ${escapeHTML(coachRecord.draws)}E · ${escapeHTML(coachRecord.losses)}D</span></div>
      </section>`
      : `<section class="coach-panel"><p class="calendar-empty">Carregando comissão técnica…</p></section>`;
  const world = state.world;
  const coachTraitLabels = {
    youth_usage: "Utilização da base",
    veteran_preference: "Preferência por veteranos",
    patience: "Paciência com jogadores",
    discipline: "Rigidez disciplinar",
    tactical_flexibility: "Flexibilidade tática",
    ambition: "Ambição",
    loyalty: "Lealdade",
    adaptability: "Adaptabilidade",
    squad_management: "Gestão de elenco",
    talent_development: "Desenvolvimento de talentos",
    potential_evaluation: "Avaliação de potencial",
    fitness_management: "Gestão física",
    offensive_preference: "Preferência ofensiva",
    pressure_tolerance: "Tolerância à pressão",
    stubbornness: "Teimosia",
  };
  const worldNewsRows = (world?.news || []).map((item) => `
    <article class="world-news-item">
      <time datetime="${escapeHTML(item.occurred_at)}">${escapeHTML(formatCareerDate(item.occurred_at.slice(0, 10)))}</time>
      <p>${escapeHTML(item.message)}</p>
    </article>`).join("");
  const worldPhaseLabels = {
    CRISIS: "Crise simulada",
    STABLE: "Estável",
    PEAK: "Grande fase",
  };
  const worldPhaseRows = (world?.club_phases || []).map((club) => `
    <article class="world-list-item">
      <div><strong>${escapeHTML(club.club_name)}</strong><span>${escapeHTML(worldPhaseLabels[club.phase] || club.phase)} · momento ${escapeHTML(club.momentum)}/100</span></div>
      <small>Indicador financeiro simulado: ${escapeHTML(club.financial_health)}/100</small>
    </article>`).join("");
  const swappedPlayerIds = new Set((world?.swaps || []).flatMap((deal) => [
    deal.player_a_id,
    deal.player_b_id,
  ]));
  const worldTransferRows = (world?.transfers || [])
    .filter((transfer) => !swappedPlayerIds.has(transfer.player_id))
    .map((transfer) => `
    <article class="world-list-item">
      <div><strong>${escapeHTML(transfer.player_name)}</strong><span>${escapeHTML(transfer.from_club_name)} → ${escapeHTML(transfer.to_club_name)}</span></div>
      <small>${escapeHTML(formatCareerDate(transfer.transfer_date))} · estimativa R$ ${escapeHTML(formatMillions(Number(transfer.estimated_fee_millions)))} mi</small>
    </article>`).join("");
  const worldSwapRows = (world?.swaps || []).map((deal) => `
    <article class="world-list-item">
      <div><strong>${escapeHTML(deal.player_a_name)} ↔ ${escapeHTML(deal.player_b_name)}</strong><span>${escapeHTML(deal.club_a_name || deal.club_a_id)} ↔ ${escapeHTML(deal.club_b_name || deal.club_b_id)}</span></div>
      <small>${escapeHTML(formatCareerDate(deal.completed_on))} · equilíbrio estimado R$ ${escapeHTML(formatMillions(Number(deal.balance_payment_millions)))} mi · sem lançamento no caixa.</small>
    </article>`).join("");
  const worldYouthRows = (world?.youth || []).map((player) => `
    <article class="world-list-item">
      <div><strong>${escapeHTML(player.player_name)}</strong><span>${escapeHTML(player.position)} · ${escapeHTML(player.age)} anos · ${escapeHTML(player.club_name)}</span></div>
      <small>Jovem gerado para esta carreira · ${escapeHTML(formatCareerDate(player.discovered_on))}</small>
    </article>`).join("");
  const worldCoachRows = (world?.ai_coaches || []).map((coach) => `
    <details class="world-coach-item">
      <summary>${escapeHTML(coach.club_name)} · reputação ${escapeHTML(coach.reputation)}/100 · ${escapeHTML(coach.matches_managed)} jogos</summary>
      <div class="world-coach-traits">${Object.entries(coachTraitLabels).map(([key, label]) => `
        <span>${escapeHTML(label)} <strong>${escapeHTML(coach.traits[key] ?? "—")}</strong></span>`).join("")}</div>
      <small>${escapeHTML(coach.record.wins)}V · ${escapeHTML(coach.record.draws)}E · ${escapeHTML(coach.record.losses)}D · perfil simulado, sem equivalência a treinador real</small>
    </details>`).join("");
  const worldPanel = world
    ? `<section class="world-panel">
        <div class="section-heading"><span>MUNDO VIVO</span><span>${world.available ? "SIMULAÇÃO DA CARREIRA" : "INDISPONÍVEL"}</span></div>
        ${world.available ? `
          <p class="market-disclaimer">${escapeHTML(world.disclaimer)} Janelas de transferências são aproximações de calendário, não regras oficiais. A IA não contrata atletas do seu clube.</p>
          <div class="world-grid">
            <section><h3>Notícias recentes</h3><div class="world-list">${worldNewsRows || `<p class="calendar-empty">As notícias surgirão conforme o mundo avançar.</p>`}</div></section>
            <section><h3>Fases dos clubes</h3><div class="world-list">${worldPhaseRows || `<p class="calendar-empty">As fases aparecem após os primeiros jogos.</p>`}</div></section>
            <section><h3>Transferências da IA</h3><div class="world-list">${worldTransferRows || `<p class="calendar-empty">Nenhuma transferência simulada nesta temporada.</p>`}</div></section>
            <section><h3>Trocas de jogadores da IA</h3><div class="world-list">${worldSwapRows || `<p class="calendar-empty">As trocas podem ocorrer nas janelas simuladas.</p>`}</div></section>
            <section><h3>Jovens de outros clubes</h3><div class="world-list">${worldYouthRows || `<p class="calendar-empty">Novas joias podem surgir em janeiro.</p>`}</div></section>
          </div>
          <details class="world-coach-list"><summary>Perfis de técnicos da IA (${worldCoachRows ? world.ai_coaches.length : 0})</summary>
            <p class="market-result-note">Os 15 traços orientam escalações e decisões; perfis e efeitos são simulados e não representam treinadores reais.</p>
            ${worldCoachRows || `<p class="calendar-empty">Os perfis serão criados quando o mundo avançar.</p>`}
          </details>
        ` : `<p class="market-disclaimer">${escapeHTML(world.reason)}</p>`}
      </section>`
    : `<section class="world-panel"><p class="calendar-empty">Carregando o mundo vivo…</p></section>`;
  const market = state.market;
  const academy = state.academy;
  const academyProspectRows = (academy?.prospects || []).map((prospect) => {
    const report = prospect.scouting_report;
    const status = prospect.status === "REPORTED"
      ? `Relatório: ${report.potential_range[0]}–${report.potential_range[1]} · confiança ${report.confidence.toLowerCase()}`
      : prospect.status === "SCOUTING"
        ? `Em observação até ${formatCareerDate(prospect.report_due_date)}`
        : "Ainda não observado";
    return `<article class="academy-prospect">
      <div><strong>${escapeHTML(prospect.name)}</strong><span>${escapeHTML(prospect.position)} · ${escapeHTML(prospect.age)} anos · SIMULADO</span><small>${escapeHTML(status)}</small>
        ${report ? `<small>${escapeHTML(report.disclaimer)}</small>` : ""}
      </div>
      ${prospect.status === "AVAILABLE" ? `<button class="button button-secondary" data-scout-prospect="${escapeHTML(prospect.prospect_id)}" ${academy.scouting_slots_used >= academy.scouting_slots_total || state.scoutingProspectId ? "disabled" : ""}>${state.scoutingProspectId === prospect.prospect_id ? "Iniciando..." : "Observar · 14 dias"}</button>` : ""}
    </article>`;
  }).join("");
  const realYouthRows = (academy?.real_youth || []).map((player) => `
    <article class="academy-prospect">
      <div><strong>${escapeHTML(player.name)}</strong><span>${escapeHTML(player.position || "Posição não informada")} · ${escapeHTML(player.age)} anos · REAL</span><small>${escapeHTML(player.birth_date_source)} · ${escapeHTML(player.source_date)} · ${escapeHTML(player.license)}</small><small>${escapeHTML(player.disclaimer)}</small></div>
    </article>`).join("");
  const academyHistoryRows = (academy?.scouting_history || []).map((entry) => `
    <article class="academy-prospect">
      <div><strong>${escapeHTML(entry.name)}</strong><span>Safra ${escapeHTML(entry.intake_year)} · SIMULADO</span><small>${entry.scouting_report ? `Relatório: ${escapeHTML(entry.scouting_report.potential_range.join("–"))} · confiança ${escapeHTML(entry.scouting_report.confidence.toLowerCase())}` : `Em observação até ${escapeHTML(formatCareerDate(entry.report_due_date))}`}</small></div>
    </article>`).join("");
  const academyPanel = academy
    ? `<section class="academy-panel">
        <div class="section-heading"><span>CATEGORIA DE BASE · SAFRA ${escapeHTML(academy.intake_year)}</span><span>${academy.scouting_slots_used}/${academy.scouting_slots_total} OBSERVAÇÕES</span></div>
        <p class="market-disclaimer">${escapeHTML(academy.disclaimer)} São gerados ${academy.prospects.length} prospectos por safra; no máximo ${academy.scouting_slots_total} podem ser observados, com relatório após ${academy.scouting_days} dias.</p>
        <h3>Jovens do elenco importado</h3>
        <p class="market-result-note">A idade só aparece quando há data de nascimento de fonte real; a presença no elenco não comprova inscrição formal na base.</p>
        <div class="academy-list">${realYouthRows || `<p class="calendar-empty">Nenhum jovem com data de nascimento verificável neste elenco importado.</p>`}</div>
        <h3>Prospectos gerados para esta carreira</h3>
        <div class="academy-list">${academyProspectRows}</div>
        ${academyHistoryRows ? `<details class="academy-history"><summary>Relatórios de safras anteriores</summary><div class="academy-list">${academyHistoryRows}</div></details>` : ""}
      </section>`
    : `<section class="academy-panel"><p class="calendar-empty">Carregando categoria de base…</p></section>`;
  const retirement = state.retirement;
  const retirementCandidates = (retirement?.candidates || []).map((player) => `
    <article class="academy-prospect">
      <div>
        <strong>${escapeHTML(player.name)}</strong>
        <span>${escapeHTML(player.age)} anos · ${escapeHTML(player.appearances)} partidas · ${escapeHTML(player.goals)} gols</span>
        <small>${escapeHTML(player.birth_date_source)} · idade verificada</small>
      </div>
      <button class="button button-secondary" data-retire-player="${escapeHTML(player.player_id)}" ${state.retiringPlayerId ? "disabled" : ""}>
        ${state.retiringPlayerId === player.player_id ? "Registrando..." : "Aposentar"}
      </button>
    </article>`).join("");
  const retirementStories = (retirement?.history || []).map((legacy) => `
    <article class="retirement-story">
      <div class="retirement-story-heading">
        <strong>${escapeHTML(legacy.player_name)}</strong>
        <span>${escapeHTML(legacy.retirement_date)} · ${escapeHTML(legacy.age)} anos · torcida ${escapeHTML(legacy.fan_reaction.toLowerCase())}</span>
      </div>
      <p>${escapeHTML(legacy.fan_message)}</p>
      <div class="retirement-stats">
        <span>${escapeHTML(legacy.appearances)} partidas</span>
        <span>${escapeHTML(legacy.goals)} gols</span>
        <span>${escapeHTML(legacy.wins)}V · ${escapeHTML(legacy.draws)}E · ${escapeHTML(legacy.losses)}D</span>
      </div>
      <small>Títulos oficiais não estão disponíveis neste registro.</small>
      ${legacy.milestones?.length ? `<ul>${legacy.milestones.map((item) => `<li>${escapeHTML(item)}</li>`).join("")}</ul>` : ""}
      ${legacy.competitions?.length ? `<small>Competições simuladas: ${legacy.competitions.map(escapeHTML).join(", ")}</small>` : ""}
      ${legacy.legacy_prospect ? `<div class="legacy-prospect"><strong>Legado da base · ficção</strong><span>${escapeHTML(legacy.legacy_prospect.name)} · ${escapeHTML(legacy.legacy_prospect.age)} anos · ${escapeHTML(legacy.legacy_prospect.position)}</span><small>${escapeHTML(legacy.legacy_prospect.disclaimer)}</small></div>` : ""}
      <small>${escapeHTML(legacy.disclaimer)}</small>
    </article>`).join("");
  const retirementPanel = retirement
    ? `<section class="retirement-panel">
        <div class="section-heading"><span>APOSENTADORIA · LEGADO</span><span>IDADE MÍNIMA ${escapeHTML(retirement.retirement_age_threshold)}</span></div>
        <p class="market-disclaimer">${escapeHTML(retirement.disclaimer)}</p>
        <h3>Elegíveis para aposentadoria voluntária</h3>
        <div class="academy-list">${retirementCandidates || `<p class="calendar-empty">${retirement.available ? `Nenhum jogador com ${retirement.retirement_age_threshold} anos ou mais e idade verificável está elegível neste elenco.` : "Aposentadorias exigem uma temporada importada."}</p>`}</div>
        <h3>Despedidas registradas</h3>
        <div class="retirement-stories">${retirementStories || `<p class="calendar-empty">Nenhum atleta se aposentou nesta carreira.</p>`}</div>
      </section>`
    : `<section class="retirement-panel"><p class="calendar-empty">Carregando histórico de aposentadorias…</p></section>`;
  const bTeam = state.bTeam;
  const bTeamSelected = new Set(
    (bTeam?.player_ids || []).filter(
      (playerId) => (bTeam?.squad || []).some(
        (player) => player.id === playerId
          && !player.injury?.retired
          && !player.injury?.loaned
          && !(player.injury?.injury_type && player.injury.return_date > state.calendar?.current_date),
      ),
    ),
  );
  const bTeamRows = (bTeam?.squad || []).map((player) => {
    const retired = Boolean(player.injury?.retired);
    const injured = Boolean(
      player.injury?.injury_type
      && player.injury.return_date > state.calendar?.current_date,
    );
    const loaned = Boolean(player.injury?.loaned);
    const unavailable = injured || retired || loaned;
    const injuryLabel = retired
      ? `Aposentado em ${formatCareerDate(player.injury.retired_at)}`
      : injured
      ? `${player.injury.injury_type === "LCA" ? "LCA" : "Lesão muscular"} · retorno ${formatCareerDate(player.injury.return_date)}`
      : loaned
        ? `Emprestado até ${formatCareerDate(player.injury.loaned_until)}`
      : Number(player.injury?.long_term_rating_penalty) > 0
        ? `Sequela técnica: −${Math.round(player.injury.long_term_rating_penalty * 100)}%`
        : "reserva do elenco principal";
    return `<label class="b-team-player">
      <input type="checkbox" name="b_team_player_ids" value="${escapeHTML(player.id)}" ${bTeamSelected.has(player.id) ? "checked" : ""} ${unavailable ? "disabled" : ""}>
      <span><strong>${escapeHTML(player.name)}</strong><small>${escapeHTML(player.position || "Posição não informada")} · ${escapeHTML(injuryLabel)}</small></span>
    </label>`;
  }).join("");
  const bTeamPanel = bTeam?.available
    ? `<section class="b-team-panel">
        <div class="section-heading"><span>TIME B · ESCALAÇÃO INDEPENDENTE</span><span>${bTeamSelected.size}/11 TITULARES</span></div>
        <p class="market-disclaimer">Escolha 11 reservas ativos, diferentes do Time A. A escalação B pode disputar amistosos; ainda não há inscrição em torneio de base.</p>
        ${!bTeam.team_a_ready
          ? `<p class="calendar-empty">Salve primeiro os 11 titulares ativos do Time A.</p>`
          : bTeam.squad.length < 11
            ? `<p class="calendar-empty">São necessários 11 reservas ativos além do Time A; disponíveis agora: ${escapeHTML(bTeam.squad.length)}.</p>`
            : `<form id="b-team-form">
                <div class="b-team-grid">${bTeamRows}</div>
                ${bTeam.invalid_selected_player_ids?.length ? `<p class="friendly-b-note">Alguns titulares salvos não estão mais ativos. Escolha substitutos.</p>` : ""}
                <div class="b-team-actions"><span id="b-team-count">${bTeamSelected.size}/11 selecionados</span><button class="button button-primary" type="submit" ${bTeamSelected.size !== 11 || state.bTeamSaving ? "disabled" : ""}>${state.bTeamSaving ? "Salvando..." : "Salvar Time B ↗"}</button></div>
              </form>`}
      </section>`
    : `<section class="b-team-panel"><p class="calendar-empty">${escapeHTML(bTeam?.reason || "Carregando Time B…")}</p></section>`;
  const friendlySetup = state.friendlySetup;
  const friendlyPanel = friendlySetup
    ? `<section class="friendly-panel">
        <div class="section-heading"><span>AMISTOSOS · RITMO DE JOGO</span><span>${friendlySetup.available ? `${friendlySetup.opponents.length} ADVERSÁRIOS` : "INDISPONÍVEL"}</span></div>
        ${friendlySetup.available && friendlySetup.opponents.length ? `
          <p class="market-disclaimer">Agende uma partida amistosa com um clube da temporada importada. Titulares/Reservas jogam, recebem minutos e podem se cansar; resultados não contam para competições nem para a forma/continuidade dos técnicos da IA.</p>
          <form id="friendly-form" class="friendly-form">
            <label for="friendly-opponent">Adversário</label>
            <select id="friendly-opponent" name="opponent_id" required>${friendlySetup.opponents.map((club) => `<option value="${escapeHTML(club.id)}">${escapeHTML(club.name)}</option>`).join("")}</select>
            <label for="friendly-team">Equipe</label>
            <select id="friendly-team" name="team_type"><option value="A">Time A</option><option value="B" ${friendlySetup.b_team_available ? "" : "disabled"}>Time B · reservas ${friendlySetup.b_team_available ? "" : "(exige 11 titulares e 11 reservas)"}</option></select>
            <label for="friendly-date">Data do amistoso</label>
            <input id="friendly-date" name="date" type="date" min="${escapeHTML(addCareerDays(friendlySetup.current_date, 1))}" max="${escapeHTML(addCareerDays(friendlySetup.current_date, 365))}" value="${escapeHTML(addCareerDays(friendlySetup.current_date, 7))}" required>
            <label for="friendly-attendance">Público esperado (opcional)</label>
            <input id="friendly-attendance" name="expected_attendance" type="number" min="0" max="100000" step="1" placeholder="Ex.: 12000">
            <label for="friendly-ticket">Ingresso médio em R$ (opcional)</label>
            <input id="friendly-ticket" name="average_ticket_price" type="number" min="0" max="1000" step="1" placeholder="Ex.: 40">
            <p class="friendly-estimate-note">Se ambos forem informados, exibiremos uma renda bruta estimada pelo usuário. Ela não é creditada ao caixa: orçamento e dinheiro disponível ainda não têm fonte confiável.</p>
            <button class="button button-primary" type="submit" ${state.friendlyScheduling ? "disabled" : ""}>${state.friendlyScheduling ? "Agendando..." : "Agendar amistoso ↗"}</button>
          </form>
          ${friendlySetup.b_team_available ? "" : `<small class="friendly-b-note">Time B indisponível: há ${escapeHTML(friendlySetup.b_team_reserve_count)} reservas ativos; são necessários 11 titulares salvos e 11 reservas.</small>`}
        ` : `<p class="calendar-empty">${escapeHTML(friendlySetup.reason || "Sem adversários elegíveis nesta temporada.")}</p>`}
      </section>`
    : `<section class="friendly-panel"><p class="calendar-empty">Carregando opções de amistoso…</p></section>`;
  const shortlistIds = new Set(market?.shortlist_ids || []);
  const marketInterestPanel = (playerId) => {
    const interest = state.marketInterest[playerId];
    if (!interest) return "";
    const basisLabels = {
      VERIFIED: "verificados",
      SIMULATED: "simulados",
      MIXED: "mistos",
      UNAVAILABLE: "indisponíveis",
    };
    const basis = interest.technical_profile_basis;
    const basisText = basis
      ? `Ratings: destino ${basisLabels[basis.destination] || "indisponíveis"}; clube atual ${basisLabels[basis.current] || "indisponíveis"}.`
      : "";
    const factors = (interest.factors || [])
      .map((factor) => `<li>${escapeHTML(factor)}</li>`)
      .join("");
    const factorOriginLabels = {
      SIMULATED: "Simulado",
      ESTIMATED: "Estimado",
      UNAVAILABLE: "Sem dados",
    };
    const factorDetails = (interest.factor_details || [])
      .map((factor) => `<article class="market-factor">
        <span>${escapeHTML(factor.label)}</span>
        <strong>${escapeHTML(factor.assessment)}</strong>
        <small>${escapeHTML(factorOriginLabels[factor.origin] || "Sem dados")}</small>
      </article>`)
      .join("");
    const factorNotes = (interest.factor_details || [])
      .map((factor) => {
        const note = interest.factor_notes?.[factor.key];
        return note
          ? `<li><strong>${escapeHTML(factor.label)}:</strong> ${escapeHTML(note)}</li>`
          : "";
      })
      .join("");
    const limitations = (interest.limitations || [])
      .map((limitation) => `<li>${escapeHTML(limitation)}</li>`)
      .join("");
    const careerSignal = interest.european_career_signal;
    const careerSignalPanel = careerSignal
      ? `<div class="career-signal">
          <strong>TRAJETÓRIA · ${escapeHTML(careerSignal.status)} · CONFIANÇA BAIXA</strong>
          <small>Perfil técnico ${escapeHTML(careerSignal.technical_profile_basis.toLowerCase())}; sinais simulados, não biográficos.</small>
          <ul>${careerSignal.factors.map((factor) => `<li>${escapeHTML(factor)}</li>`).join("")}</ul>
          <small>${careerSignal.limitations.map(escapeHTML).join(" ")}</small>
        </div>`
      : "";
    return `<div class="market-interest">
      <strong>${escapeHTML(interest.status)} · CONFIANÇA ${escapeHTML(interest.confidence)}</strong>
      <small>${escapeHTML(basisText)}</small>
      <div class="market-factor-grid">${factorDetails}</div>
      ${factors ? `<details><summary>Como os fatores afetaram a avaliação</summary><ul>${factors}</ul></details>` : ""}
      ${careerSignalPanel}
      <details><summary>Como interpretar os fatores e limites</summary><ul>${factorNotes}${limitations}</ul></details>
    </div>`;
  };
  const marketInterestButton = (playerId) => `
    <button class="button button-secondary" data-market-interest="${escapeHTML(playerId)}" ${state.marketEvaluatingPlayerId === playerId ? "disabled" : ""}>
      ${state.marketEvaluatingPlayerId === playerId ? "Avaliando..." : "Avaliar interesse"}
    </button>`;
  const availableOfferPlayers = (state.lineup?.squad || []).filter((player) => (
    !player.injury?.injury_type
    && !player.injury?.retired
    && !player.injury?.loaned
  ));
  const marketOfferForm = (player) => {
    const result = state.marketOfferResults[player.player_id];
    const proposalFactors = (result?.player_interest?.factor_details || [])
      .map((factor) => `<li><strong>${escapeHTML(factor.label)}:</strong> ${escapeHTML(factor.assessment)} · ${escapeHTML(factor.origin === "UNAVAILABLE" ? "sem dados" : factor.origin === "ESTIMATED" ? "estimado" : "simulado")}</li>`)
      .join("");
    return `<details class="market-offer">
      <summary>Propor contratação</summary>
      <form data-market-offer="${escapeHTML(player.player_id)}">
        <label>Atleta incluído (opcional)
          <select name="offered_player_id">
            <option value="">Sem jogador</option>
            ${availableOfferPlayers.map((ownPlayer) => `
              <option value="${escapeHTML(ownPlayer.id)}">${escapeHTML(ownPlayer.name)} · ${escapeHTML(ownPlayer.position || "posição não informada")}</option>`).join("")}
          </select>
        </label>
        <label>Parcela estimada em dinheiro (R$ mi)
          <input name="cash_offer_millions" type="number" min="0" max="500" step="0.1" value="0">
        </label>
        <button class="button button-secondary" type="submit" ${state.marketOfferSavingPlayerId ? "disabled" : ""}>
          ${state.marketOfferSavingPlayerId === player.player_id ? "Enviando..." : "Enviar proposta"}
        </button>
      </form>
      ${result ? `<div class="market-result-note"><p><strong>${result.status === "ACCEPTED" ? "Aceita" : result.status === "PLAYER_DECLINED" ? "Recusada pelo atleta" : "Recusada pelo clube"}:</strong> ${escapeHTML(result.description)}${result.player_interest ? `<br>Interesse estimado: ${escapeHTML(result.player_interest.status)} · confiança ${escapeHTML(result.player_interest.confidence)}.` : ""}<br>${escapeHTML(result.disclaimer)}</p>${proposalFactors ? `<details><summary>Fatores considerados</summary><ul>${proposalFactors}</ul></details>` : ""}</div>` : ""}
    </details>`;
  };
  const marketRows = (market?.players || []).map((player) => {
      const shortlisted = shortlistIds.has(player.player_id);
      return `<article class="market-player">
        <div class="market-player-info">
          <strong>${escapeHTML(player.player_name)}</strong>
          <span>${escapeHTML(player.position || "Posição não informada")} · ${escapeHTML(player.club_name)}</span>
          <small>${escapeHTML(formatMarketContract(player))}</small>
          <small>${escapeHTML(player.source)} · ${escapeHTML(player.source_date)} · ${escapeHTML(player.license)}</small>
          <small>${escapeHTML(formatSimulatedMarketValue(player.simulated_market_value))}</small>
          ${marketInterestPanel(player.player_id)}
        </div>
        <div class="market-player-actions">
          ${marketInterestButton(player.player_id)}
          <button class="button button-secondary" data-shortlist-player="${escapeHTML(player.player_id)}" ${state.marketSavingPlayerId === player.player_id ? "disabled" : ""}>
            ${state.marketSavingPlayerId === player.player_id ? "Salvando..." : shortlisted ? "Remover alvo" : "Observar"}
          </button>
          ${marketOfferForm(player)}
        </div>
      </article>`;
  }).join("");
  const shortlistRows = (market?.shortlist || []).map((player) => `
      <article class="market-player">
        <div class="market-player-info">
          <strong>${escapeHTML(player.player_name)}</strong>
          <span>Último elenco observado: ${escapeHTML(player.club_name)}</span>
          <small>${escapeHTML(formatMarketContract(player))}</small>
          <small>${escapeHTML(player.source)} · ${escapeHTML(player.source_date)} · ${escapeHTML(player.license)}</small>
          <small>${escapeHTML(formatSimulatedMarketValue(player.simulated_market_value))}</small>
          ${marketInterestPanel(player.player_id)}
        </div>
        <div class="market-player-actions">
          ${marketInterestButton(player.player_id)}
          <button class="button button-secondary" data-shortlist-player="${escapeHTML(player.player_id)}" ${state.marketSavingPlayerId === player.player_id ? "disabled" : ""}>
            ${state.marketSavingPlayerId === player.player_id ? "Salvando..." : "Remover alvo"}
          </button>
        </div>
      </article>`).join("");
  const marketPanel = market
      ? `<section class="market-panel">
          <div class="section-heading"><span>MERCADO · OBSERVAÇÃO</span><span>${market.available ? `${shortlistIds.size} ALVOS SALVOS` : "ELENCOS INDISPONÍVEIS"}</span></div>
          ${market.available ? `
            <p class="market-disclaimer">Jogadores de outros elencos ativos na temporada. Valores em R$ milhões são estimativas simuladas; estar listado não significa estar à venda. Propostas consideram valores estimados e necessidade posicional, mas não confirmam salários ou interesse real. A parcela em dinheiro não é debitada: o save não possui orçamento transferível confiável.</p>
            <div class="market-shortlist">
              <h3>Alvos observados</h3>
              ${shortlistRows || `<p class="calendar-empty">Nenhum alvo salvo nesta carreira.</p>`}
            </div>
            <form id="market-search" class="market-search">
              <label for="market-query">Buscar atleta, clube ou posição</label>
              <input id="market-query" name="query" maxlength="80" value="${escapeHTML(state.marketQuery)}" placeholder="Ex.: atacante, Santos">
              <button class="button button-primary" type="submit">Buscar <span aria-hidden="true">↗</span></button>
            </form>
            <div class="market-list">${marketRows || `<p class="calendar-empty">Nenhum atleta encontrado. Tente outra busca.</p>`}</div>
            ${market.total > market.limit ? `<p class="market-result-note">Mostrando ${market.limit} de ${market.total} atletas. Refine a busca para encontrar outros.</p>` : ""}
          ` : `<p class="market-disclaimer">${escapeHTML(market.reason)}</p>`}
        </section>`
      : `<section class="market-panel"><p class="calendar-empty">Carregando mercado…</p></section>`;
  const playerConditions = (calendar.player_conditions || []).map((player) => {
    const fitness = Math.round(Math.max(0, Math.min(100, Number(player.fitness) || 0)));
    const rhythm = Math.round(Math.max(65, Math.min(100, Number(player.competitive_rhythm) || 100)));
    const retired = player.retired_at && player.retired_at <= calendar.current_date;
    const injured = player.injury_type && player.injury_return_date > calendar.current_date;
    const returning = player.rehab_until_date && player.rehab_until_date > calendar.current_date
      && player.injury_return_date <= calendar.current_date;
    const condition = retired
      ? "Aposentado"
      : injured
      ? "Lesionado"
      : fitness <= 45 ? "Cansado" : fitness <= 70 ? "Em recuperação" : "Disponível";
    const origin = player.rating_origin === "REAL"
      ? "Resistência verificada"
      : player.rating_origin === "ESTIMATED"
        ? "Resistência estimada"
        : "Resistência simulada";
    const injury = retired
      ? `Aposentado em ${formatCareerDate(player.retired_at)}`
      : injured
      ? `${player.injury_type === "LCA" ? "LCA" : "Lesão muscular"} · retorno previsto ${formatCareerDate(player.injury_return_date)}`
      : Number(player.long_term_rating_penalty) > 0
        ? `Sequela técnica modelada: −${Math.round(player.long_term_rating_penalty * 100)}%`
        : "";
    return `<article class="fitness-player">
      <div class="fitness-player-heading"><strong>${escapeHTML(player.name)}</strong><span>${condition}</span></div>
      <div class="fitness-meter" role="meter" aria-label="Condição física de ${escapeHTML(player.name)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${fitness}">
        <span style="width:${fitness}%"></span>
      </div>
      <div class="fitness-player-meta"><span>${fitness}% de condição</span><span>${origin}</span></div>
      <div class="fitness-player-meta"><span>Ritmo competitivo</span><strong>${rhythm}%</strong></div>
      ${injury ? `<div class="fitness-injury-note">${escapeHTML(injury)}</div>` : ""}
      ${returning ? `<div class="fitness-injury-note">Retorno gradual pós-lesão · liberação completa em ${escapeHTML(formatCareerDate(player.rehab_until_date))}</div>` : ""}
    </article>`;
  }).join("");
  const lineup = state.lineup || { available: false, squad: [], player_ids: [] };
  const squad = lineup.squad || [];
  const isInjured = (player) => Boolean(
    player.injury?.injury_type && player.injury.return_date > calendar.current_date,
  );
  const isRetired = (player) => Boolean(player.injury?.retired);
  const isLoaned = (player) => Boolean(player.injury?.loaned);
  const isUnavailable = (player) => isInjured(player) || isRetired(player) || isLoaned(player);
  const availableLineupIds = new Set(
    squad.filter((player) => !isUnavailable(player)).map((player) => player.id),
  );
  const selectedLineup = new Set(
    (lineup.player_ids || []).filter((playerId) => availableLineupIds.has(playerId)),
  );
  const lineupCount = selectedLineup.size;
  const roles = lineup.roles || {};
  const lineupPlayers = squad.map((player) => {
    const role = roles[player.id] || player.tactical_profile?.role || "balanced";
    const profile = player.tactical_profile || {};
    const retired = isRetired(player);
    const injured = isInjured(player);
    const loaned = isLoaned(player);
    const unavailable = retired || injured || loaned;
    const injuryLabel = retired
      ? `Aposentado em ${formatCareerDate(player.injury.retired_at)}`
      : injured
      ? `${player.injury.injury_type === "LCA" ? "LCA" : "Lesão muscular"} · retorno ${formatCareerDate(player.injury.return_date)}`
      : loaned
        ? `Emprestado ao ${player.injury.loaned_to_club_name} até ${formatCareerDate(player.injury.loaned_until)}`
      : Number(player.injury?.long_term_rating_penalty) > 0
        ? `Sequela técnica: −${Math.round(player.injury.long_term_rating_penalty * 100)}%`
        : "";
    const basis = profile.rating_basis === "VERIFIED"
      ? "verificado"
      : profile.rating_basis === "MIXED"
        ? "misto"
        : "simulado";
    return `<div class="lineup-player-row">
      <label class="lineup-player">
        <input type="checkbox" name="player_ids" value="${escapeHTML(player.id)}" ${selectedLineup.has(player.id) ? "checked" : ""} ${unavailable ? "disabled" : ""}>
        <span class="lineup-shirt">${escapeHTML(player.shirt_number ?? "—")}</span>
        <span class="lineup-player-info"><strong>${escapeHTML(player.name)}</strong><small>${escapeHTML(player.position || "Posição não informada")}${injuryLabel ? ` · ${escapeHTML(injuryLabel)}` : ""}</small></span>
      </label>
      <div class="player-role-control">
        <select data-player-role="${escapeHTML(player.id)}" aria-label="Função de ${escapeHTML(player.name)}" ${unavailable ? "disabled" : ""}>
          ${Object.entries(ROLE_LABELS).map(([value, label]) => `
            <option value="${value}" ${role === value ? "selected" : ""}>${label}</option>`).join("")}
        </select>
        <small data-role-fit-label="${escapeHTML(player.id)}">Adequação ${roleFit(profile, role)}/100 · ${basis}</small>
      </div>
    </div>`;
  }).join("");
  const tactics = state.tactics || { formation: "4-4-2", style: "balanced" };
  const formations = [
    "4-4-2", "4-3-3", "4-2-3-1", "4-1-4-1", "4-4-1-1", "4-5-1",
    "4-1-2-1-2", "4-2-2-2", "4-3-1-2", "4-3-2-1", "4-2-4",
    "3-5-2", "3-4-3", "3-4-2-1", "3-4-1-2", "3-3-1-3",
    "3-6-1", "5-3-2", "5-4-1", "5-2-3",
  ];
  const styles = [
    ["balanced", "Equilibrado"],
    ["possession", "Posse de bola"],
    ["tiki_taka", "Tiki-taka"],
    ["gegenpressing", "Gegenpressing"],
    ["high_press", "Pressão alta"],
    ["pressing", "Pressão alta (clássico)"],
    ["counter", "Contra-ataque"],
    ["direct", "Jogo direto"],
    ["defensive_block", "Retranca defensiva"],
    ["attacking", "Futebol ofensivo"],
    ["wing_play", "Jogo pelas laterais"],
    ["central_play", "Jogo pelo centro"],
    ["rapid_transitions", "Transições rápidas"],
    ["reactive", "Futebol reativo"],
    ["physical", "Jogo físico"],
    ["positional", "Jogo de posição"],
  ];
  const tacticsPanel = `<section class="tactics-panel">
    <div class="section-heading"><span>PLANO TÁTICO</span><span>EFEITOS SIMULADOS</span></div>
    <p class="lineup-intro">Escolha entre 20 formações e 15 estilos. Os efeitos simulados mudam controle, criação, proteção defensiva e desgaste; nenhum plano garante resultado.</p>
    <form id="tactics-form">
      <label class="tactic-field">FORMAÇÃO
        <select name="formation">${formations.map((formation) => `
          <option value="${formation}" ${tactics.formation === formation ? "selected" : ""}>${formation}</option>`).join("")}</select>
      </label>
      <label class="tactic-field">ESTILO DE JOGO
        <select name="style">${styles.map(([value, label]) => `
          <option value="${value}" ${tactics.style === value ? "selected" : ""}>${label}</option>`).join("")}</select>
      </label>
      <button class="button button-primary" type="submit" ${state.tacticsSaving ? "disabled" : ""}>${state.tacticsSaving ? "Salvando..." : "Salvar plano tático"} <span aria-hidden="true">↗</span></button>
    </form>
  </section>`;
  const lineupPanel = lineup.available && squad.length >= 11
    ? `<section class="lineup-panel">
        <div class="section-heading"><span>ESCALAÇÃO TITULAR</span><span id="lineup-count">${lineupCount}/11 SELECIONADOS</span></div>
        <p class="lineup-intro">Escolha 11 titulares ativos e defina funções individuais. Jogadores lesionados ficam indisponíveis até o retorno; sequelas são identificadas no perfil.</p>
        ${availableLineupIds.size < 11 ? `<p class="friendly-b-note">Há apenas ${availableLineupIds.size} jogadores disponíveis; não é possível salvar 11 titulares no momento.</p>` : ""}
        ${lineupPlayers
          ? `<form id="lineup-form"><div class="lineup-grid">${lineupPlayers}</div>
            <div class="lineup-actions"><span class="lineup-hint">O motor simula substituições automaticamente.</span>
              <button class="button button-primary" type="submit" ${lineupCount !== 11 || state.lineupSaving ? "disabled" : ""}>${state.lineupSaving ? "Salvando..." : "Salvar escalação"} <span aria-hidden="true">↗</span></button>
            </div></form>`
          : `<p class="calendar-empty">Este clube não possui jogadores ativos importados para a data atual.</p>`}
      </section>`
    : lineup.available
      ? `<section class="lineup-panel">
          <div class="section-heading"><span>ESCALAÇÃO TITULAR</span><span>${squad.length}/11 JOGADORES</span></div>
          <p class="calendar-empty">São necessários pelo menos 11 jogadores ativos no elenco importado.</p>
        </section>`
    : `<section class="lineup-panel">
        <div class="section-heading"><span>ESCALAÇÃO TITULAR</span><span>INDISPONÍVEL</span></div>
        <p class="calendar-empty">A escalação manual precisa de uma temporada importada com elenco disponível.</p>
      </section>`;
  const availableLoanPlayers = squad.filter((player) =>
    !isUnavailable(player),
  );
  const loanDestinations = state.loans?.opponents || [];
  const loanRecords = state.loans?.records || [];
  const loanRows = loanRecords.map((loan) => {
    const performance = loan.performance || {};
    const recommendation = ({
      FEW_OPPORTUNITIES: "Poucas oportunidades",
      OUTSTANDING: "Ótimo desempenho",
      ON_TRACK: "Dentro do esperado",
    })[performance.recommendation] || "Acompanhamento";
    const actions = loan.status === "ACTIVE"
      ? `<div class="loan-actions">
          <button class="button button-secondary" data-loan-decision="KEEP" data-loan-player="${escapeHTML(loan.player_id)}">Manter</button>
          <button class="button button-secondary" data-loan-decision="RETURN" data-loan-player="${escapeHTML(loan.player_id)}">Retorno antecipado</button>
          <button class="button button-secondary" data-loan-decision="SELL" data-loan-player="${escapeHTML(loan.player_id)}">Venda definitiva</button>
          <button class="button button-secondary" data-loan-decision="INTEGRATE_NEXT_SEASON" data-loan-player="${escapeHTML(loan.player_id)}">Integrar na próxima temporada</button>
        </div>`
      : `<small>Empréstimo ${loan.status === "SOLD" ? "encerrado em venda" : "encerrado"}.</small>`;
    const reportHistory = (loan.reports || []).slice(-3).map((report) =>
      `<small>${escapeHTML(report.month)} · ${escapeHTML(report.matches)} jogos · ${escapeHTML(report.minutes)} min · nota ${escapeHTML(report.average_rating ?? "—")}</small>`
    ).join("");
    return `<article class="loan-row">
      <div class="loan-row-heading"><strong>${escapeHTML(loan.player_name)}</strong><span>${escapeHTML(loan.to_club_name)} · até ${escapeHTML(formatCareerDate(loan.end_date))}</span></div>
      <p>${escapeHTML(performance.matches)} jogos · ${escapeHTML(performance.minutes)} min · ${escapeHTML(performance.goals)} gols · ${escapeHTML(performance.assists)} assistências · nota média ${escapeHTML(performance.average_rating ?? "—")} · físico ${escapeHTML(performance.fitness ?? "—")}% · evolução estimada +${escapeHTML(performance.overall_evolution ?? 0)}</p>
      <strong class="loan-recommendation">${recommendation}</strong>
      ${loan.next_season_plan ? `<small>Plano salvo: integração na próxima temporada.</small>` : ""}
      ${reportHistory}
      ${actions}
    </article>`;
  }).join("");
  const loanPanel = `<section class="loan-panel">
    <div class="section-heading"><span>EMPRÉSTIMOS · ACOMPANHAMENTO</span><span>${loanRecords.filter((loan) => loan.status === "ACTIVE").length} ATIVOS</span></div>
    <p class="market-disclaimer">Relatórios automáticos mensais usam minutos e eventos realmente gerados nas partidas simuladas. Empréstimos não geram taxa, divisão salarial ou efeito no caixa; retorno, venda e plano de integração são decisões do save.</p>
    ${lineup.available && loanDestinations.length && availableLoanPlayers.length ? `
      <form id="loan-form" class="loan-form">
        <label>Jogador<select name="player_id" required>${availableLoanPlayers.map((player) => `<option value="${escapeHTML(player.id)}">${escapeHTML(player.name)} · ${escapeHTML(player.position || "posição não informada")}</option>`).join("")}</select></label>
        <label>Clube de destino<select name="destination_club_id" required>${loanDestinations.map((club) => `<option value="${escapeHTML(club.id)}">${escapeHTML(club.name)}</option>`).join("")}</select></label>
        <label>Retorno previsto<input name="end_date" type="date" min="${escapeHTML(addCareerDays(calendar.current_date, 1))}" max="${escapeHTML(addCareerDays(calendar.current_date, 365))}" value="${escapeHTML(addCareerDays(calendar.current_date, 180))}" required></label>
        <button class="button button-primary" type="submit" ${state.loanSaving ? "disabled" : ""}>${state.loanSaving ? "Registrando..." : "Emprestar jogador"} ↗</button>
      </form>` : `<p class="calendar-empty">${lineup.available ? "Não há atletas elegíveis ou destinos para emprestar nesta temporada." : "Empréstimos exigem elencos importados."}</p>`}
    <div class="loan-list">${loanRows || `<p class="calendar-empty">Nenhum empréstimo registrado nesta carreira.</p>`}</div>
  </section>`;
  app.innerHTML = `
    <div class="app-shell">
      <header class="topbar">
        <a class="brand-lockup brand-link" href="#" id="career-home">${brand()}<span>MODO<br>CARREIRA</span></a>
        <div class="topbar-meta"><span class="status-label"><span class="live-dot"></span> SAVE 0${save.slot}</span><span class="topbar-divider"></span><span>${escapeHTML(state.user.display_name)}</span></div>
      </header>
      <main class="career-page">
        <button class="back-link" id="career-back"><span aria-hidden="true">←</span> TODAS AS CARREIRAS</button>
        <section class="career-hero">
          <div class="career-hero-copy"><span class="eyebrow">TEMPORADA ${escapeHTML(save.season_start)} <span class="hero-separator">/</span> DIA ${escapeHTML(calendar.current_day)}</span><h1>${escapeHTML(save.career_name)}<span class="accent-dot">.</span></h1><p>${escapeHTML(formatCareerDate(calendar.current_date))} · ${escapeHTML(clubName)}</p></div>
          <span class="club-crest career-crest" style="--club-color:${escapeHTML(club?.color || "#83bd4c")}">${escapeHTML(clubShort)}</span>
        </section>
        ${state.notice ? `<div class="notice ${state.noticeKind || ""}" role="status">${escapeHTML(state.notice)}</div>` : ""}
        <section class="clock-panel">
          <div><span class="eyebrow muted">RELÓGIO DA CARREIRA</span><strong>${escapeHTML(formatCareerDate(calendar.current_date))}</strong><span>Dia ${escapeHTML(calendar.current_day)} · dados avançam somente ao seu comando</span></div>
          <div class="clock-actions">
            <button class="button button-secondary" data-advance-days="1" ${state.advancing ? "disabled" : ""}>Avançar 1 dia</button>
            <button class="button button-primary" data-advance-days="7" ${state.advancing ? "disabled" : ""}>Avançar 7 dias <span aria-hidden="true">↗</span></button>
          </div>
        </section>
        ${financePanel}
        ${standingsPanel}
        ${awardsPanel}
        ${coachPanel}
        ${worldPanel}
        ${academyPanel}
        ${retirementPanel}
        ${bTeamPanel}
        ${friendlyPanel}
        ${marketPanel}
        ${loanPanel}
        <section class="career-calendar">
          <div class="calendar-panel">
            <div class="section-heading"><span>PRÓXIMOS EVENTOS</span><span>${calendar.upcoming_events.length} AGENDADOS</span></div>
            ${upcomingEvents || `<p class="calendar-empty">Nenhum evento ou partida foi importado/agendado para este save.</p>`}
          </div>
          <div class="calendar-panel timeline-panel">
            <div class="section-heading"><span>LINHA DO TEMPO</span><span>EVENTOS REGISTRADOS</span></div>
            ${recentEvents || `<p class="calendar-empty">A carreira ainda não avançou nenhum dia.</p>`}
          </div>
        </section>
        ${tacticsPanel}
        ${lineupPanel}
        <section class="fitness-panel">
          <div class="section-heading"><span>CONDIÇÃO DO ELENCO</span><span>${(calendar.player_conditions || []).length} JOGADORES</span></div>
          ${playerConditions
            ? `<div class="fitness-grid">${playerConditions}</div>`
            : `<p class="calendar-empty">A condição individual aparece após uma partida com elencos importados completos.</p>`}
          <p class="fitness-note">A fadiga e o ritmo competitivo variam por jogador; minutos em campo recuperam ritmo gradualmente. Após lesões, o atleta volta com limite progressivo de minutos. Ratings simulados não são dados reais.</p>
        </section>
        <p class="calendar-disclaimer">${calendar.has_fixture_events
          ? "Resultados simulados sem ratings técnicos confiáveis. Físico individual só entra no cálculo quando há elencos completos; origem de cada rating é indicada."
          : "Sem partidas importadas; nenhuma será inventada."} Janelas de transferência ainda dependem de regras configuráveis por competição/temporada.</p>
        <div class="career-footnote"><span>SAVE 0${save.slot} · CRIADO ${escapeHTML(new Date(`${save.created_at}Z`).toLocaleDateString("pt-BR"))}</span><span>OS DADOS DA CARREIRA PERTENCEM AO SEU SAVE</span></div>
      </main>
    </div>`;
  document.querySelector("#career-home").addEventListener("click", (event) => {
    event.preventDefault();
    goToDashboard();
  });
  document.querySelector("#career-back").addEventListener("click", goToDashboard);
  document.querySelectorAll("[data-advance-days]").forEach((button) => {
    button.addEventListener("click", () => advanceCareer(Number(button.dataset.advanceDays)));
  });
  const marketSearch = document.querySelector("#market-search");
  if (marketSearch) marketSearch.addEventListener("submit", searchMarket);
  const friendlyForm = document.querySelector("#friendly-form");
  if (friendlyForm) friendlyForm.addEventListener("submit", scheduleFriendly);
  const loanForm = document.querySelector("#loan-form");
  if (loanForm) loanForm.addEventListener("submit", schedulePlayerLoan);
  document.querySelectorAll("[data-loan-decision]").forEach((button) => {
    button.addEventListener("click", () => decidePlayerLoan(
      button.dataset.loanPlayer,
      button.dataset.loanDecision,
    ));
  });
  document.querySelectorAll("[data-shortlist-player]").forEach((button) => {
    button.addEventListener("click", () => toggleMarketTarget(button.dataset.shortlistPlayer));
  });
  document.querySelectorAll("[data-market-interest]").forEach((button) => {
    button.addEventListener("click", () => evaluateMarketInterest(button.dataset.marketInterest));
  });
  document.querySelectorAll("[data-market-offer]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      submitMarketOffer(form.dataset.marketOffer, form);
    });
  });
  document.querySelectorAll("[data-scout-prospect]").forEach((button) => {
    button.addEventListener("click", () => scoutYouthProspect(button.dataset.scoutProspect));
  });
  document.querySelectorAll("[data-retire-player]").forEach((button) => {
    button.addEventListener("click", () => retirePlayer(button.dataset.retirePlayer));
  });
  const lineupForm = document.querySelector("#lineup-form");
  if (lineupForm) {
    lineupForm.addEventListener("change", (event) => {
      updateLineupCount();
      if (event.target.matches("[data-player-role]")) updateRoleFit(event.target);
    });
    lineupForm.addEventListener("submit", saveLineup);
  }
  const bTeamForm = document.querySelector("#b-team-form");
  if (bTeamForm) {
    bTeamForm.addEventListener("change", updateBTeamCount);
    bTeamForm.addEventListener("submit", saveBTeam);
  }
  document.querySelector("#tactics-form").addEventListener("submit", saveTactics);
}

function roleFit(profile, role) {
  const ratings = profile.technical_ratings || {};
  const skills = ROLE_SKILLS[role] || ROLE_SKILLS.balanced;
  return Math.round(
    skills.reduce((total, skill) => total + (Number(ratings[skill]) || 50), 0)
    / skills.length,
  );
}

function updateRoleFit(select) {
  const player = state.lineup?.squad.find(
    (item) => item.id === select.dataset.playerRole,
  );
  if (!player) return;
  const profile = player.tactical_profile || {};
  const label = [...document.querySelectorAll("[data-role-fit-label]")]
    .find((item) => item.dataset.roleFitLabel === select.dataset.playerRole);
  if (!label) return;
  const basis = profile.rating_basis === "VERIFIED"
    ? "verificado"
    : profile.rating_basis === "MIXED"
      ? "misto"
      : "simulado";
  label.textContent = `Adequação ${roleFit(profile, select.value)}/100 · ${basis}`;
}

function updateLineupCount() {
  const form = document.querySelector("#lineup-form");
  if (!form) return;
  const count = form.querySelectorAll('input[name="player_ids"]:checked').length;
  const countLabel = document.querySelector("#lineup-count");
  const submit = form.querySelector('button[type="submit"]');
  countLabel.textContent = `${count}/11 SELECIONADOS`;
  submit.disabled = count !== 11 || state.lineupSaving;
}

function updateBTeamCount(event) {
  const form = event.currentTarget;
  const selectedCount = form.querySelectorAll(
    'input[name="b_team_player_ids"]:checked',
  ).length;
  const count = form.querySelector("#b-team-count");
  const submit = form.querySelector('button[type="submit"]');
  if (count) count.textContent = `${selectedCount}/11 selecionados`;
  if (submit) submit.disabled = selectedCount !== 11 || state.bTeamSaving;
}

async function saveLineup(event) {
  event.preventDefault();
  if (!state.selectedSave || state.lineupSaving) return;
  const slot = state.selectedSave.slot;
  const playerIds = [...event.currentTarget.querySelectorAll(
    'input[name="player_ids"]:checked',
  )].map((input) => input.value);
  const availableIds = new Set(
    (state.lineup?.squad || [])
      .filter((player) => !player.injury?.retired)
      .filter((player) => !player.injury?.injury_type || player.injury.return_date <= state.calendar?.current_date)
      .map((player) => player.id),
  );
  const roles = Object.fromEntries(
    [...event.currentTarget.querySelectorAll("[data-player-role]")]
      .filter((select) => availableIds.has(select.dataset.playerRole))
      .map((select) => [
      select.dataset.playerRole,
      select.value,
      ]),
  );
  if (playerIds.length !== 11) return;
  state.lineupSaving = true;
  state.notice = "";
  render();
  try {
    const data = await request(`/api/saves/${slot}/lineup`, {
      method: "POST",
      body: JSON.stringify({ player_ids: playerIds, roles }),
    });
    state.lineup = { ...state.lineup, ...data.lineup };
    state.notice = "Escalação salva para os próximos jogos.";
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.lineupSaving = false;
    render();
  }
}

async function saveBTeam(event) {
  event.preventDefault();
  if (!state.selectedSave || state.bTeamSaving) return;
  const form = event.currentTarget;
  const playerIds = [...form.querySelectorAll(
    'input[name="b_team_player_ids"]:checked',
  )].map((input) => input.value);
  if (playerIds.length !== 11) return;
  state.bTeamSaving = true;
  state.notice = "";
  render();
  try {
    const slot = state.selectedSave.slot;
    await request(`/api/saves/${slot}/b-team`, {
      method: "POST",
      body: JSON.stringify({ player_ids: playerIds }),
    });
    const [bTeamData, friendlyData] = await Promise.all([
      request(`/api/saves/${slot}/b-team`),
      request(`/api/saves/${slot}/friendlies`),
    ]);
    state.bTeam = bTeamData.b_team;
    state.friendlySetup = friendlyData.friendlies;
    state.notice = "Escalação independente do Time B salva.";
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.bTeamSaving = false;
    render();
  }
}

async function saveTactics(event) {
  event.preventDefault();
  if (!state.selectedSave || state.tacticsSaving) return;
  const slot = state.selectedSave.slot;
  const form = new FormData(event.currentTarget);
  state.tacticsSaving = true;
  state.notice = "";
  render();
  try {
    const data = await request(`/api/saves/${slot}/tactics`, {
      method: "POST",
      body: JSON.stringify({
        formation: form.get("formation"),
        style: form.get("style"),
      }),
    });
    state.tactics = data.tactics;
    state.notice = "Plano tático salvo para os próximos jogos.";
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.tacticsSaving = false;
    render();
  }
}

async function advanceCareer(days) {
  if (state.advancing || !state.selectedSave) return;
  const slot = state.selectedSave.slot;
  state.advancing = true;
  state.notice = "";
  render();
  try {
    const data = await request(`/api/saves/${slot}/advance`, {
      method: "POST",
      body: JSON.stringify({
        days,
        idempotency_key: crypto.randomUUID(),
      }),
    });
    state.calendar = data.calendar;
    const marketQuery = encodeURIComponent(state.marketQuery);
    const [standingsData, financeData, coachData, worldData, marketData, academyData, retirementData, friendlyData, bTeamData] = await Promise.all([
      request(`/api/saves/${slot}/standings`),
      request(`/api/saves/${slot}/finance`),
      request(`/api/saves/${slot}/coach`),
      request(`/api/saves/${slot}/world`),
      request(`/api/saves/${slot}/market?q=${marketQuery}`),
      request(`/api/saves/${slot}/academy`),
      request(`/api/saves/${slot}/retirement`),
      request(`/api/saves/${slot}/friendlies`),
      request(`/api/saves/${slot}/b-team`),
    ]);
    state.finance = financeData.finance;
    state.standings = standingsData.standings;
    state.coach = coachData.coach;
    state.world = worldData.world;
    state.market = marketData.market;
    state.academy = academyData.academy;
    state.retirement = retirementData.retirement;
    state.friendlySetup = friendlyData.friendlies;
    state.bTeam = bTeamData.b_team;
    state.marketInterest = {};
    await refreshSession();
    state.selectedSave = state.saves.find((save) => save.slot === slot);
    const lineupData = await request(`/api/saves/${slot}/lineup`);
    state.lineup = lineupData.lineup;
    const dayLabel = data.advance.advanced_days === 1
      ? "1 dia"
      : `${data.advance.advanced_days} dias`;
    const eventLabelText = data.advance.processed_events === 1
      ? "1 evento processado"
      : `${data.advance.processed_events} eventos processados`;
    state.notice = `Avancei ${dayLabel}; ${eventLabelText}.`;
    state.noticeKind = "success";
  } catch (error) {
    state.notice = error.message;
    state.noticeKind = "error";
  } finally {
    state.advancing = false;
    render();
  }
}

async function deleteSave(slot) {
  if (!window.confirm(`Apagar permanentemente o save do slot 0${slot}?`)) return;
  try {
    await request(`/api/saves/${slot}`, { method: "DELETE" });
    await refreshSession();
    showNotice(`O save do slot 0${slot} foi apagado.`);
  } catch (error) {
    showNotice(error.message, "error");
  }
}

async function logout() {
  try {
    await request("/api/logout", { method: "POST", body: "{}" });
    state.user = null;
    state.csrf = "";
    state.saves = [];
    state.screen = "auth";
    state.authMode = "login";
    state.notice = "";
    render();
  } catch (error) {
    showNotice(error.message, "error");
  }
}

async function refreshSession() {
  const data = await request("/api/session");
  if (!data.authenticated) {
    state.user = null;
    state.csrf = "";
    state.saves = [];
    state.screen = "auth";
    render();
    return;
  }
  state.user = data.user;
  state.csrf = data.csrf_token;
  state.saves = data.saves;
}

function goToDashboard() {
  state.screen = "dashboard";
  state.pendingSlot = null;
  state.selectedSave = null;
  state.calendar = null;
  state.advancing = false;
  state.notice = "";
  render();
}

async function boot() {
  try {
    const [session, catalog, seasonCatalog] = await Promise.all([
      request("/api/session"),
      request("/api/clubs"),
      request("/api/catalog/seasons"),
    ]);
    state.clubs = catalog.clubs;
    state.catalogSeasons = seasonCatalog.seasons;
    if (session.authenticated) {
      state.user = session.user;
      state.csrf = session.csrf_token;
      state.saves = session.saves;
      state.screen = "dashboard";
    }
    render();
  } catch {
    app.innerHTML = `<main class="offline-screen"><span class="brand-mark">MC</span><h1>Não foi possível conectar.</h1><p>Atualize a página. Se o problema continuar, confira se o servidor está em execução.</p><button class="button button-primary" id="retry">Tentar novamente</button></main>`;
    document.querySelector("#retry").addEventListener("click", () => window.location.reload());
  }
}

boot();
