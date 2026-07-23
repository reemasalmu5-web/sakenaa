"""
سكينة (Sakina) — Backend (ملف واحد موحّد)
==========================================

القاعدة الذهبية لكامل هذا الملف:
  - الذكاء الاصطناعي (Groq) يُستخدم فقط في ثلاث مهام محدودة جدًا:
      1) تصنيف مشاعر المستخدم إلى فئات مغلقة (enum) — JSON فقط.
      2) صياغة "رسالة مواساة" إنسانية دافئة وطبيعية، بدون أي اقتباس أو ادّعاء قرآني/حديثي.
      3) إعادة صياغة تفسير الآية (المأخوذ حرفيًا من Quran.com) بأسلوب مبسّط جدًا،
         دون إضافة أو حذف أي معنى أو حكم شرعي جديد — تبسيط أسلوب فقط.
  - أي نص قرآني (آية / تفسير أصلي / صوت) يُجلب حصرًا من Quran.com API.
  - أي نص حديث نبوي يُجلب حصرًا من hadith-api (نسخة عربية موثوقة لصحيح البخاري/مسلم/الترمذي)،
    ولا يُعرض أي حديث إلا بعد أن يُطابق فعليًا نصًا حقيقيًا موجودًا في المصدر الرسمي —
    لا يوجد أي تخمين لأرقام الأحاديث في الكود.
  - لا يوجد أي مسار في الكود يسمح لنص AI حر إنه يُعرض للمستخدم كآية أو حديث.
"""

import os
import re
import sqlite3
import json
from contextlib import contextmanager
from typing import Optional

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings
from groq import Groq
from dotenv import load_dotenv

load_dotenv()


# ============================================================
# 1) الإعدادات (Settings)
# ============================================================

class Settings(BaseSettings):
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_model: str = "llama-3.3-70b-versatile"
    quran_api_base: str = "https://api.quran.com/api/v4"
    hadith_api_base: str = "https://cdn.jsdelivr.net/gh/fawazahmed0/hadith-api@1"
    db_path: str = os.path.join(os.path.dirname(__file__), "data", "sakina.db")
    cors_origins: list[str] = ["*"]  # في الإنتاج: حدّدها بدومين الفرونت إند فقط


settings = Settings()


# ============================================================
# 2) الفئات العاطفية المغلقة (Closed Emotion Enum)
#    هذي القائمة هي "الجدار" اللي يمنع AI يرجع أي نص حر
#    بدل فئة محددة مسبقًا.
# ============================================================

ALLOWED_EMOTIONS = [
    "sadness",        # حزن
    "anxiety",        # قلق
    "fear",           # خوف
    "guilt",          # شعور بالذنب
    "loneliness",     # وحدة
    "hopelessness",   # يأس
    "anger",          # غضب
    "grief",          # فقدان/حداد
    "confusion",      # حيرة وضياع
    "regret",         # ندم
    "gratitude",      # امتنان
    "patience_needed",# حاجة للصبر
    "repentance",     # توبة
    "hope",           # أمل
    "fatigue",        # إرهاق نفسي
]


# ============================================================
# 3) قاعدة البيانات (SQLite) — جدول ربط المشاعر بالآيات
#    هذا الجدول مُراجَع يدويًا مسبقًا (seed)، ما يتغيّر وقت التشغيل.
#    القيم هنا فقط "مراجع" (رقم سورة:رقم آية) — النص الفعلي
#    يُجلب لاحقًا من Quran.com API، فما فيه أي نص قرآني مكتوب هنا.
# ============================================================

@contextmanager
def get_db():
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    os.makedirs(os.path.dirname(settings.db_path), exist_ok=True)
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS emotion_verse_mapping (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                emotion TEXT NOT NULL,
                surah_number INTEGER NOT NULL,
                ayah_number INTEGER NOT NULL,
                priority INTEGER DEFAULT 1
            )
        """)
        conn.commit()

        existing = conn.execute("SELECT COUNT(*) as c FROM emotion_verse_mapping").fetchone()["c"]
        if existing == 0:
            seed_emotion_mapping(conn)

        init_hadith_db(conn)


def seed_emotion_mapping(conn: sqlite3.Connection):
    """
    مراجع الآيات فقط (سورة:آية) — بدون نص. هذي بيانات مُراجَعة يدويًا،
    ويُفضّل لاحقًا أن يراجعها شخص متخصص في التفسير قبل الإنتاج الفعلي.
    """
    seed_data = [
        # (emotion, surah, ayah, priority)
        ("sadness", 94, 5, 1),          # الشرح: إن مع العسر يسرا
        ("sadness", 94, 6, 2),
        ("sadness", 12, 86, 1),         # يوسف: إنما أشكو بثي وحزني إلى الله
        ("anxiety", 13, 28, 1),         # الرعد: ألا بذكر الله تطمئن القلوب
        ("anxiety", 2, 286, 1),         # البقرة: لا يكلف الله نفسا إلا وسعها
        ("fear", 3, 173, 1),            # آل عمران: حسبنا الله ونعم الوكيل
        ("fear", 9, 40, 2),             # التوبة: لا تحزن إن الله معنا
        ("guilt", 39, 53, 1),           # الزمر: لا تقنطوا من رحمة الله
        ("guilt", 3, 135, 2),
        ("loneliness", 50, 16, 1),      # ق: ونحن أقرب إليه من حبل الوريد
        ("loneliness", 9, 40, 2),
        ("hopelessness", 39, 53, 1),
        ("hopelessness", 12, 87, 2),    # يوسف: لا ييأس من روح الله
        ("anger", 3, 134, 1),           # آل عمران: والكاظمين الغيظ
        ("anger", 42, 37, 2),
        ("grief", 2, 156, 1),           # البقرة: إنا لله وإنا إليه راجعون
        ("grief", 2, 155, 2),
        ("confusion", 65, 2, 1),        # الطلاق: ومن يتق الله يجعل له مخرجا
        ("confusion", 65, 3, 2),
        ("regret", 39, 53, 1),
        ("regret", 25, 70, 2),          # الفرقان: التوبة تبدّل السيئات حسنات
        ("gratitude", 14, 7, 1),        # إبراهيم: لئن شكرتم لأزيدنكم
        ("gratitude", 16, 18, 2),
        ("patience_needed", 2, 153, 1), # استعينوا بالصبر والصلاة
        ("patience_needed", 3, 200, 2),
        ("repentance", 39, 53, 1),
        ("repentance", 66, 8, 2),       # التحريم: توبوا إلى الله توبة نصوحا
        ("hope", 39, 53, 1),
        ("hope", 94, 5, 2),
        ("fatigue", 94, 5, 1),
        ("fatigue", 2, 286, 2),
    ]
    conn.executemany(
        "INSERT INTO emotion_verse_mapping (emotion, surah_number, ayah_number, priority) VALUES (?, ?, ?, ?)",
        seed_data
    )
    conn.commit()


def get_verses_for_emotions(emotions: list[str], limit: int = 3) -> list[dict]:
    """يرجع أفضل مراجع الآيات (سورة:آية) للفئات العاطفية المُعطاة، بدون تكرار."""
    placeholders = ",".join("?" * len(emotions))
    with get_db() as conn:
        rows = conn.execute(
            f"""
            SELECT DISTINCT surah_number, ayah_number, MIN(priority) as best_priority
            FROM emotion_verse_mapping
            WHERE emotion IN ({placeholders})
            GROUP BY surah_number, ayah_number
            ORDER BY best_priority ASC
            LIMIT ?
            """,
            (*emotions, limit)
        ).fetchall()
    return [{"surah": r["surah_number"], "ayah": r["ayah_number"]} for r in rows]


# ============================================================
# 3-ب) جدول ربط المشاعر بالأحاديث (نفس فلسفة جدول الآيات تمامًا)
#    ⚠️ فرق مهم عن جدول الآيات: هنا ما نخزّن "رقم حديث" لأن أرقام
#    الأحاديث تختلف بين المصادر ويسهل الخطأ فيها. بدلاً من ذلك نخزّن
#    "مقطع نصي مميز" (snippet) من متن الحديث المشهور، ووقت التشغيل
#    نبحث عنه فعليًا داخل النص الرسمي المُجلب من hadith-api. إذا ما
#    طابق المقطع أي حديث حقيقي في المصدر، الحديث ببساطة لا يُعرض —
#    أفضل من عرض حديث بدون تأكد إنه مطابق فعلاً للمصدر الموثوق.
# ============================================================

def init_hadith_db(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS emotion_hadith_mapping (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emotion TEXT NOT NULL,
            collection TEXT NOT NULL,
            snippet TEXT NOT NULL,
            priority INTEGER DEFAULT 1
        )
    """)
    conn.commit()

    existing = conn.execute("SELECT COUNT(*) as c FROM emotion_hadith_mapping").fetchone()["c"]
    if existing == 0:
        seed_emotion_hadith_mapping(conn)


def seed_emotion_hadith_mapping(conn: sqlite3.Connection):
    """
    ⚠️ ملاحظة مهمة قبل الإنتاج: هذي المقاطع مكتوبة من الذاكرة استنادًا لأحاديث
    مشهورة جدًا ومتفق عليها، لكنها لم تُطابَق آليًا بعد مقابل hadith-api وقت كتابة
    هذا الكود. يُنصح بشدة بمراجعتها من شخص متخصص في الحديث، أو بتشغيل الفحص
    السريع أسفل هذا الجدول (verify_hadith_seed) قبل الاعتماد عليها في الإنتاج.
    التصميم آمن بطبيعته: أي مقطع لا يُطابق نصًا حقيقيًا في المصدر لن يُعرض إطلاقًا.
    """
    seed_data = [
        # (emotion, collection, snippet مميز من المتن, priority)
        ("anger", "bukhari", "ليس الشديد بالصرعة", 1),           # الغضب: الشديد من يملك نفسه عند الغضب
        ("anxiety", "muslim", "عجبا لأمر المؤمن", 1),             # القلق: أمر المؤمن كله خير
        ("hope", "muslim", "عجبا لأمر المؤمن", 2),
        ("patience_needed", "bukhari", "ما يصيب المسلم من نصب", 1),  # الصبر: المصائب تكفّر الذنوب
        ("grief", "bukhari", "ما يصيب المسلم من نصب", 2),
        ("gratitude", "tirmidhi", "من لا يشكر الناس لا يشكر الله", 1),
        ("fear", "tirmidhi", "احفظ الله يحفظك", 1),               # الخوف: التوكل وحفظ الله
        ("loneliness", "muslim", "من نفس عن مؤمن كربة", 1),       # الوحدة/الفرج بعد الشدة
        ("hopelessness", "muslim", "من نفس عن مؤمن كربة", 2),
        ("fatigue", "muslim", "المؤمن القوي خير وأحب إلى الله", 1),
    ]
    conn.executemany(
        "INSERT INTO emotion_hadith_mapping (emotion, collection, snippet, priority) VALUES (?, ?, ?, ?)",
        seed_data
    )
    conn.commit()


def get_hadith_ref_for_emotions(emotions: list[str]) -> Optional[dict]:
    """يرجع أفضل مرجع حديث واحد (لتفادي إثقال الواجهة) للفئات العاطفية المُعطاة."""
    placeholders = ",".join("?" * len(emotions))
    with get_db() as conn:
        row = conn.execute(
            f"""
            SELECT collection, snippet, MIN(priority) as best_priority
            FROM emotion_hadith_mapping
            WHERE emotion IN ({placeholders})
            GROUP BY collection, snippet
            ORDER BY best_priority ASC
            LIMIT 1
            """,
            (*emotions,)
        ).fetchone()
    if not row:
        return None
    return {"collection": row["collection"], "snippet": row["snippet"]}


# ============================================================
# 4) نماذج البيانات (Pydantic Schemas)
# ============================================================

class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=3, max_length=2000)


class EmotionClassification(BaseModel):
    """استجابة AI المُقيَّدة — فئات مغلقة فقط، ما فيه حقل لنص حر يُعرض للمستخدم."""
    emotions: list[str]
    intensity: str  # "low" | "medium" | "high"

    @field_validator("emotions")
    @classmethod
    def validate_emotions(cls, v):
        # الحارس الأهم: أي فئة مو موجودة بالقائمة المغلقة تُرفض فورًا
        filtered = [e for e in v if e in ALLOWED_EMOTIONS]
        if not filtered:
            raise ValueError("لم يتم التعرف على فئات عاطفية صالحة")
        return filtered

    @field_validator("intensity")
    @classmethod
    def validate_intensity(cls, v):
        return v if v in ("low", "medium", "high") else "medium"


class VerseResult(BaseModel):
    surah_name_ar: str
    surah_name_en: str
    surah_number: int
    ayah_number: int
    text_uthmani: str
    translation: Optional[str] = None
    tafsir: Optional[str] = None          # التفسير الأصلي كما هو من Quran.com
    tafsir_simple: Optional[str] = None   # نفس التفسير، بصياغة مبسّطة جدًا (AI يعيد الصياغة فقط)
    audio_url: Optional[str] = None


class HadithResult(BaseModel):
    collection_key: str            # bukhari / muslim / tirmidhi ...
    collection_name_ar: str        # صحيح البخاري / صحيح مسلم ...
    hadith_number: Optional[str] = None
    text_ar: str
    translation: Optional[str] = None


class AnalyzeResponse(BaseModel):
    detected_emotions: list[str]
    verses: list[VerseResult]
    hadith: Optional[HadithResult] = None
    gentle_message: str


# ============================================================
# 5) طبقة الذكاء الاصطناعي — تصنيف المشاعر فقط (Groq)
#    ⚠️ ممنوع منعًا باتًا أن تطلب من الموديل أي نص قرآني هنا.
# ============================================================

groq_client = Groq(api_key=settings.groq_api_key)

CLASSIFIER_SYSTEM_PROMPT = f"""أنت مصنّف مشاعر نفسي محايد. مهمتك الوحيدة:
قراءة نص المستخدم وتحديد الفئات العاطفية الموجودة فيه.

القيود الصارمة:
- يجب أن تختار من هذه القائمة فقط: {", ".join(ALLOWED_EMOTIONS)}
- ممنوع منعًا باتًا كتابة أي آية قرآنية أو نص ديني أو تفسير.
- ممنوع كتابة أي نص خارج تنسيق JSON المطلوب.
- أرجع النتيجة بصيغة JSON فقط بهذا الشكل بالضبط:
{{"emotions": ["emotion1", "emotion2"], "intensity": "low|medium|high"}}
"""


def classify_emotions(user_text: str) -> EmotionClassification:
    try:
        completion = groq_client.chat.completions.create(
            model=settings.groq_model,
            messages=[
                {"role": "system", "content": CLASSIFIER_SYSTEM_PROMPT},
                {"role": "user", "content": user_text},
            ],
            response_format={"type": "json_object"},
            temperature=0.3,
            max_tokens=200,
        )
        raw = completion.choices[0].message.content
        data = json.loads(raw)
        return EmotionClassification(**data)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"فشل تصنيف المشاعر: {e}")


# ============================================================
# 6) طبقة الذكاء الاصطناعي — رسالة المواساة (Groq)
#    ⚠️ مقيّدة بنفس الصرامة: تعاطف إنساني بدون أي اقتباس قرآني.
#    الهدف: أن يشعر المستخدم أنه "مسموع" فعلاً قبل أي شيء آخر —
#    مثل صديق حنون يرد عليه مباشرة على كلامه، لا رسالة عامة جاهزة.
# ============================================================

COMFORT_SYSTEM_PROMPT = """أنت "سكينة" — صوت إنساني حنون جدًا، دافئ، وطبيعي، يقرأ كلام
شخص عبّر للتو عمّا يشعر به، ويرد عليه مباشرة قبل أي شيء آخر.

مهمتك: اكتب رسالة مواساة أولى، 3 إلى 5 جمل، بالعربية الفصحى البسيطة القريبة من القلب
(مو رسمية ولا جافة، ومو عامية سوقية أيضًا — نبرة دافئة كأنها من شخص يهتم فعلاً).

كيف تكتبها:
- ابدأ بالإشارة إلى ما قاله المستخدم تحديدًا بكلماته أو معناها، لا بعبارة عامة تصلح لأي أحد.
  اجعله يشعر أنك فهمت تفصيل ما مرّ به، لا فقط اسم الشعور.
- اعترف بصعوبة ما يمر به بصدق، بدون تهوين وبدون مبالغة درامية.
- طمّنه بأن ما يشعر به إنساني ومفهوم، وأنه ليس وحيدًا فيه.
- اختم بلمسة رجاء ولطف هادئة تمهّد نفسيًا لاستقبال آية بعد قليل، دون أن تذكر القرآن
  أو تعد بأنه "سيجد آية" — فقط جو نفسي مهيّئ ومطمئن.
- تجنب الجمل الجاهزة/الكليشيهات المكررة ("كل شيء سيكون بخير") إلا إذا جاءت بصياغة
  طبيعية غير مستهلكة.

قيود صارمة (لا استثناء):
- ممنوع منعًا باتًا كتابة أي آية قرآنية أو جزء منها أو "قال الله تعالى" أو حديث نبوي.
- ممنوع الاقتباس الديني بأي صيغة، ولو غير مباشرة.
- لا تفتِ ولا تُصدر أي حكم شرعي أو نصيحة طبية/نفسية إكلينيكية.
- لا تستخدم تحذيرات أو نصائح عملية (خطوات، أرقام، جهات اتصال) — فقط احتواء إنساني.
- فقط كلام إنساني داعم وحنون، بصياغة تخص هذا الشخص تحديدًا لا رسالة عامة.
"""


def generate_gentle_message(user_text: str, emotions: list[str], intensity: str) -> str:
    try:
        completion = groq_client.chat.completions.create(
            model=settings.groq_model,
            messages=[
                {"role": "system", "content": COMFORT_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"نص المستخدم كما كتبه بالضبط:\n\"{user_text}\"\n\n"
                        f"الفئات العاطفية المُصنّفة: {', '.join(emotions)}\n"
                        f"شدة الشعور: {intensity}\n\n"
                        "اكتب رسالة المواساة الآن."
                    ),
                },
            ],
            temperature=0.75,
            max_tokens=220,
        )
        return completion.choices[0].message.content.strip()
    except Exception:
        # حتى لو فشلت رسالة المواساة، التطبيق يكمل ويعرض الآيات بدون توقف كامل
        return "أسمعك، وما تشعر به له وزنه ومكانه. خذ نفسًا، أنت لست وحدك في هذا."


# ============================================================
# 6-ب) طبقة الذكاء الاصطناعي — تبسيط التفسير فقط (Groq)
#    ⚠️ يُمنع تمامًا توليد أي معنى جديد أو حكم شرعي جديد هنا.
#    المدخل الوحيد المسموح هو نص التفسير الرسمي القادم من Quran.com،
#    والمخرج هو نفس المعنى بصياغة أبسط وأقصر فقط — إعادة صياغة، لا تأليف.
# ============================================================

TAFSIR_SIMPLIFY_SYSTEM_PROMPT = """أنت تعيد صياغة نص تفسير قرآني رسمي (مُعطى لك حرفيًا)
بلغة عربية بسيطة جدًا وقريبة، يفهمها أي شخص مهما كان مستوى ثقافته الدينية.

قيود صارمة:
- ممنوع الإضافة: لا تُدخل أي معنى، حكم شرعي، أو تفصيل غير موجود في النص المُعطى لك.
- ممنوع الحذف الذي يغيّر المعنى: بسّط الأسلوب فقط، لا تحذف فكرة جوهرية.
- ممنوع الاجتهاد الشخصي أو إبداء رأي أو إفتاء.
- اكتب 2 إلى 3 جمل قصيرة فقط، بأسلوب حنون وهادئ يناسب شخصًا يبحث عن طمأنينة.
- لا تبدأ بعبارات مثل "هذا التفسير يعني" — اكتب المعنى مباشرة وكأنك تشرحه لصديق.
"""


def simplify_tafsir(original_tafsir: str) -> Optional[str]:
    if not original_tafsir or not original_tafsir.strip():
        return None
    try:
        completion = groq_client.chat.completions.create(
            model=settings.groq_model,
            messages=[
                {"role": "system", "content": TAFSIR_SIMPLIFY_SYSTEM_PROMPT},
                {"role": "user", "content": f"نص التفسير الرسمي:\n{original_tafsir}"},
            ],
            temperature=0.4,
            max_tokens=200,
        )
        return completion.choices[0].message.content.strip()
    except Exception:
        # عند الفشل، ما فيه بديل مُختلق — نرجع None ويعرض الفرونت إند التفسير الأصلي فقط
        return None


# ============================================================
# 7) عميل Quran.com API — المصدر الوحيد لأي نص قرآني
# ============================================================

async def fetch_verse_from_quran_api(surah: int, ayah: int) -> VerseResult:
    verse_key = f"{surah}:{ayah}"
    url = f"{settings.quran_api_base}/verses/by_key/{verse_key}"
    params = {
        "language": "ar",
        "words": "false",
        "translations": "131",   # ترجمة معتمدة (صحيح انترناشونال - عربي مبسط حسب توفر المعرف)
        "tafsirs": "169",        # تفسير الميسر
        "fields": "text_uthmani",
        "audio": "7",            # قارئ افتراضي (مشاري العفاسي مثلاً حسب معرف API)
    }
    chapter_url = f"{settings.quran_api_base}/chapters/{surah}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        verse_resp = await client.get(url, params=params)
        chapter_resp = await client.get(chapter_url, params={"language": "ar"})

        if verse_resp.status_code != 200 or chapter_resp.status_code != 200:
            raise HTTPException(status_code=502, detail="تعذّر جلب الآية من Quran.com API")

        verse_data = verse_resp.json().get("verse", {})
        chapter_data = chapter_resp.json().get("chapter", {})

    translation_text = None
    if verse_data.get("translations"):
        translation_text = verse_data["translations"][0].get("text")

    tafsir_text = None
    if verse_data.get("tafsirs"):
        tafsir_text = verse_data["tafsirs"][0].get("text")

    audio_url = None
    if verse_data.get("audio") and verse_data["audio"].get("url"):
        audio_url = "https://verses.quran.com/" + verse_data["audio"]["url"]

    return VerseResult(
        surah_name_ar=chapter_data.get("name_arabic", ""),
        surah_name_en=chapter_data.get("name_simple", ""),
        surah_number=surah,
        ayah_number=ayah,
        text_uthmani=verse_data.get("text_uthmani", ""),
        translation=translation_text,
        tafsir=tafsir_text,
        audio_url=audio_url,
    )


# ============================================================
# 7-ب) عميل hadith-api — المصدر الوحيد لأي نص حديث نبوي
#    ⚠️ لا يوجد أي رقم حديث مكتوب يدويًا في الكود يُستخدم مباشرة.
#    بدل ذلك: نجلب مجموعة الحديث كاملة (وتُخزَّن مؤقتًا بالذاكرة)،
#    ثم نبحث فعليًا عن المقطع المطلوب داخل النص الرسمي. لا تطابق = لا عرض.
# ============================================================

HADITH_COLLECTIONS_AR = {
    "bukhari": "صحيح البخاري",
    "muslim": "صحيح مسلم",
    "tirmidhi": "سنن الترمذي",
    "abudawud": "سنن أبي داود",
    "nasai": "سنن النسائي",
    "ibnmajah": "سنن ابن ماجه",
}

# تخزين مؤقت بالذاكرة لكل مجموعة حديث تم تحميلها، لتفادي إعادة تحميل
# الملف الكامل (قد يكون كبيرًا) في كل طلب.
_hadith_cache: dict[str, list[dict]] = {}

_ARABIC_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u06D6-\u06DC\u06DF-\u06E8\u06EA-\u06ED\u0670\u0640]")


def _normalize_arabic(text: str) -> str:
    """يشيل التشكيل والتطويل عشان المطابقة النصية تكون موثوقة بغض النظر عن التشكيل."""
    return _ARABIC_DIACRITICS.sub("", text or "")


async def _load_hadith_edition(edition: str) -> list[dict]:
    if edition in _hadith_cache:
        return _hadith_cache[edition]
    url = f"{settings.hadith_api_base}/editions/{edition}.json"
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                _hadith_cache[edition] = []
                return []
            data = resp.json()
    except Exception:
        _hadith_cache[edition] = []
        return []

    hadiths = data.get("hadiths", []) if isinstance(data, dict) else []
    _hadith_cache[edition] = hadiths
    return hadiths


async def fetch_hadith_by_snippet(collection: str, arabic_snippet: str) -> Optional[HadithResult]:
    """
    يبحث عن المقطع داخل النص العربي الرسمي (hadith-api). لا يُعرض شيء إلا لو
    وُجدت مطابقة حقيقية فعلية — بدون أي تخمين أو افتراض لرقم الحديث.
    """
    ara_edition = f"ara-{collection}"
    hadiths = await _load_hadith_edition(ara_edition)
    if not hadiths:
        return None

    target = _normalize_arabic(arabic_snippet)
    match = None
    for h in hadiths:
        if target and target in _normalize_arabic(h.get("text", "")):
            match = h
            break
    if not match:
        return None

    hadith_number = str(match.get("hadithnumber") or match.get("number") or "") or None

    translation_text = None
    if hadith_number:
        try:
            eng_url = f"{settings.hadith_api_base}/editions/eng-{collection}/{hadith_number}.json"
            async with httpx.AsyncClient(timeout=10.0) as client:
                eng_resp = await client.get(eng_url)
                if eng_resp.status_code == 200:
                    eng_data = eng_resp.json()
                    eng_hadiths = eng_data.get("hadiths", [])
                    if isinstance(eng_hadiths, list) and eng_hadiths:
                        translation_text = eng_hadiths[0].get("text")
                    elif isinstance(eng_hadiths, dict):
                        translation_text = eng_hadiths.get("text")
        except Exception:
            translation_text = None

    return HadithResult(
        collection_key=collection,
        collection_name_ar=HADITH_COLLECTIONS_AR.get(collection, collection),
        hadith_number=hadith_number,
        text_ar=match.get("text", ""),
        translation=translation_text,
    )


# ============================================================
# 8) تطبيق FastAPI + الـ Endpoint الرئيسي
# ============================================================

app = FastAPI(title="سكينة (Sakina) API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze(request: AnalyzeRequest):
    # 1) تصنيف المشاعر عبر AI (بدون أي نص قرآني)
    classification = classify_emotions(request.text)

    # 2) جلب مراجع الآيات المناسبة من قاعدة البيانات المحلية المُراجَعة
    verse_refs = get_verses_for_emotions(classification.emotions, limit=3)
    if not verse_refs:
        raise HTTPException(status_code=404, detail="لم يتم العثور على آيات مناسبة")

    # 3) جلب النص الفعلي لكل آية من Quran.com API فقط
    verses = [await fetch_verse_from_quran_api(v["surah"], v["ayah"]) for v in verse_refs]

    # 3-ب) تبسيط التفسير الرسمي لكل آية (إعادة صياغة فقط، بدون أي إضافة)
    for verse in verses:
        if verse.tafsir:
            verse.tafsir_simple = simplify_tafsir(verse.tafsir)

    # 3-ج) محاولة إضافة حديث نبوي واحد مناسب (اختياري — يُعرض فقط لو تطابق فعليًا)
    hadith = None
    hadith_ref = get_hadith_ref_for_emotions(classification.emotions)
    if hadith_ref:
        hadith = await fetch_hadith_by_snippet(hadith_ref["collection"], hadith_ref["snippet"])

    # 4) توليد رسالة مواساة أولى (AI مقيّد، بدون آيات) — تأتي قبل عرض الآيات
    gentle_message = generate_gentle_message(
        request.text, classification.emotions, classification.intensity
    )

    return AnalyzeResponse(
        detected_emotions=classification.emotions,
        verses=verses,
        hadith=hadith,
        gentle_message=gentle_message,
    )


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/admin/verify-hadith-seed")
async def verify_hadith_seed():
    """
    أداة فحص للمطوّر فقط (شغّلها مرة قبل الإنتاج): تتأكد إن كل مقطع (snippet)
    بجدول emotion_hadith_mapping فعلاً موجود داخل نص hadith-api الرسمي، وترجع
    لك نص الحديث الكامل ورقمه لمراجعته يدويًا. أي "not_found" يعني إن المقطع
    يحتاج تصحيح أو حذف قبل النشر — والتطبيق أصلاً لن يعرضه للمستخدم تلقائيًا.
    """
    with get_db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT emotion, collection, snippet FROM emotion_hadith_mapping"
        ).fetchall()

    results = []
    for r in rows:
        found = await fetch_hadith_by_snippet(r["collection"], r["snippet"])
        results.append({
            "emotion": r["emotion"],
            "collection": r["collection"],
            "snippet": r["snippet"],
            "status": "found" if found else "not_found",
            "hadith_number": found.hadith_number if found else None,
            "matched_text": found.text_ar if found else None,
        })
    return {"results": results}
