// سكينة (Sakina) — عنوان الـ Backend المحلي (السيرفر اللي شغّلته بالنافذة السوداء)
const API_BASE = "http://127.0.0.1:8000";

const feelingInput = document.getElementById("feelingInput");
const submitBtn = document.getElementById("submitBtn");
const loadingBox = document.getElementById("loadingBox");
const errorBox = document.getElementById("errorBox");
const errorText = document.getElementById("errorText");
const resultsContainer = document.getElementById("resultsContainer");

submitBtn.addEventListener("click", handleSubmit);
feelingInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
    handleSubmit();
  }
});

async function handleSubmit() {
  const text = feelingInput.value.trim();

  hideError();
  clearResults();

  if (text.length < 3) {
    showError("اكتب شوي أكثر عشان أقدر أفهم شعورك بشكل أفضل 🌿");
    return;
  }

  setLoading(true);

  try {
    const response = await fetch(`${API_BASE}/analyze`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });

    if (!response.ok) {
      const errData = await response.json().catch(() => ({}));
      throw new Error(errData.detail || "حدث خطأ أثناء التحليل");
    }

    const data = await response.json();
    renderResults(data);
  } catch (err) {
    showError(
      err.message === "Failed to fetch"
        ? "تعذّر الاتصال بالسيرفر. تأكد إن النافذة السوداء (uvicorn) لسا شغّالة."
        : err.message
    );
  } finally {
    setLoading(false);
  }
}

function setLoading(isLoading) {
  submitBtn.disabled = isLoading;
  loadingBox.classList.toggle("show", isLoading);
}

function showError(message) {
  errorText.textContent = message;
  errorBox.classList.add("show");
}

function hideError() {
  errorBox.classList.remove("show");
}

function clearResults() {
  resultsContainer.innerHTML = "";
}

function renderResults(data) {
  clearResults();

  // الرسالة اللطيفة أول شي
  if (data.gentle_message) {
    const banner = document.createElement("p");
    banner.className = "gentle-banner";
    banner.textContent = data.gentle_message;
    resultsContainer.appendChild(banner);
    requestAnimationFrame(() => banner.classList.add("show"));
  }

  // بطاقة لكل آية
  data.verses.forEach((verse, index) => {
    const card = buildVerseCard(verse);
    resultsContainer.appendChild(card);
    setTimeout(() => card.classList.add("show"), 200 + index * 250);
  });

  // بطاقة الحديث النبوي (إن وُجدت مطابقة موثوقة)
  if (data.hadith) {
    const hadithCard = buildHadithCard(data.hadith);
    resultsContainer.appendChild(hadithCard);
    setTimeout(
      () => hadithCard.classList.add("show"),
      200 + data.verses.length * 250
    );
  }

  // زر "جرّب من جديد" بالأسفل
  const againBtn = document.createElement("button");
  againBtn.className = "again-btn";
  againBtn.textContent = "جرّب من جديد";
  againBtn.addEventListener("click", () => {
    feelingInput.value = "";
    clearResults();
    feelingInput.focus();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });
  resultsContainer.appendChild(againBtn);

  setTimeout(() => {
    resultsContainer.scrollIntoView({ behavior: "smooth", block: "start" });
  }, 150);
}

function buildVerseCard(verse) {
  const card = document.createElement("div");
  card.className = "result-card";

  card.innerHTML = `
    <div class="corner tl"></div>
    <div class="corner tr"></div>
    <div class="corner bl"></div>
    <div class="corner br"></div>

    <div class="kind-badge">آية قرآنية</div>
    <p class="verse-text">${escapeHtml(verse.text_uthmani || "")}</p>
    <p class="verse-meta">سورة ${escapeHtml(verse.surah_name_ar || "")} <span>·</span> آية ${verse.ayah_number}</p>

    <div class="divider"></div>

    ${
      verse.translation
        ? `<p class="translation-text">${escapeHtml(verse.translation)}</p>`
        : ""
    }

    ${
      verse.tafsir_simple
        ? `<div class="tafsir-block">
             <div class="tafsir-label">ببساطة، وش يعني هذا؟</div>
             <div class="tafsir-text">${escapeHtml(verse.tafsir_simple)}</div>
           </div>`
        : ""
    }

    ${
      verse.tafsir
        ? `<details class="tafsir-full">
             <summary>التفسير الكامل</summary>
             <div class="tafsir-text">${escapeHtml(verse.tafsir)}</div>
           </details>`
        : ""
    }

    <div class="actions">
      ${
        verse.audio_url
          ? `<button class="audio-btn" data-audio="${escapeHtml(verse.audio_url)}">🔊 استماع للتلاوة</button>`
          : ""
      }
    </div>
  `;

  const audioBtn = card.querySelector(".audio-btn");
  if (audioBtn) {
    audioBtn.addEventListener("click", () => {
      const audio = new Audio(audioBtn.dataset.audio);
      audio.play();
    });
  }

  return card;
}

function buildHadithCard(hadith) {
  const card = document.createElement("div");
  card.className = "result-card hadith-card";

  card.innerHTML = `
    <div class="corner tl"></div>
    <div class="corner tr"></div>
    <div class="corner bl"></div>
    <div class="corner br"></div>

    <div class="kind-badge hadith">حديث نبوي شريف</div>
    <p class="verse-text hadith-text">${escapeHtml(hadith.text_ar || "")}</p>
    <p class="verse-meta">
      ${escapeHtml(hadith.collection_name_ar || "")}
      ${hadith.hadith_number ? `<span>·</span> رقم ${escapeHtml(String(hadith.hadith_number))}` : ""}
    </p>

    <div class="divider"></div>

    ${
      hadith.translation
        ? `<p class="translation-text">${escapeHtml(hadith.translation)}</p>`
        : ""
    }
  `;

  return card;
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}
