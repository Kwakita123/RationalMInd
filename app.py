from multiprocessing.dummy import connection

from flask import Flask, render_template, request, redirect, url_for, session
import psycopg
import requests
from datetime import datetime, timezone
import hashlib
import os
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from analysis import analyze_reflection
from dotenv import load_dotenv
load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL environment variable is not set.")

# =========================================================
# TIMEZONE
# =========================================================

# Illinois uses America/Chicago.
# This automatically handles CST and CDT.
ILLINOIS_TIMEZONE = ZoneInfo("America/Chicago")


def convert_to_illinois_time(timestamp):

    if not timestamp:
        return timestamp

    try:

        # SQLite CURRENT_TIMESTAMP is stored in UTC.
        utc_time = datetime.strptime(
            timestamp,
            "%Y-%m-%d %H:%M:%S"
        ).replace(
            tzinfo=timezone.utc
        )

        # Convert UTC → Illinois time.
        local_time = utc_time.astimezone(
            ILLINOIS_TIMEZONE
        )

        return local_time.strftime(
            "%B %d, %Y at %I:%M %p"
        )

    except (ValueError, TypeError):

        return timestamp

class HybridRow(dict):
    """A PostgreSQL row that supports both row["column"] and row[0]."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def hybrid_row(cursor):

    if cursor.description is None:
        return lambda values: HybridRow()

    columns = [column.name for column in cursor.description]

    def make_row(values):

        data = dict(zip(columns, values))

        for key, value in data.items():

            if key == "created_at" and isinstance(value, datetime):

                data[key] = value.strftime(
                    "%Y-%m-%d %H:%M:%S"
                )

        return HybridRow(data)

    return make_row


def get_db():
    connection = psycopg.connect(
        DATABASE_URL,
        row_factory=hybrid_row
    )
    return connection


# =========================================================
# LESSONS
# =========================================================

lessons = [

    # Emotional Intelligence

    {
        "category": "Emotional Intelligence",
        "title": "Understanding Emotions",
        "description":
        "Emotions are signals that provide information about our experiences. They influence decisions, but they do not have to control our actions.",
        "question":
        "What information is this emotion providing%s"
    },

    {
        "category": "Emotional Intelligence",
        "title": "Emotional Regulation",
        "description":
        "Regulation does not mean eliminating emotions. It means creating enough space to respond intentionally.",
        "question":
        "How can I acknowledge this emotion without immediately reacting%s"
    },

    # Psychology

    {
        "category": "Psychology",
        "title": "Cognitive Biases",
        "description":
        "The human mind uses shortcuts to make decisions efficiently. These shortcuts can sometimes create inaccurate interpretations.",
        "question":
        "What assumptions might be influencing my perspective%s"
    },

    {
        "category": "Psychology",
        "title": "Cognitive Distortions",
        "description":
        "People sometimes develop inaccurate thinking patterns such as all-or-nothing thinking or overgeneralization.",
        "question":
        "Am I viewing this situation more negatively than the evidence suggests%s"
    },

    # Philosophy

    {
        "category": "Philosophy",
        "title": "Stoic Control",
        "description":
        "Stoicism emphasizes separating what we can control from what we cannot control.",
        "question":
        "What part of this situation is actually within my control%s"
    },

    {
        "category": "Philosophy",
        "title": "Identity and Growth",
        "description":
        "Personal development requires seeing yourself as adaptable rather than defined permanently by past experiences.",
        "question":
        "What type of person am I trying to become%s"
    },

    # Decision Science

    {
        "category": "Decision Science",
        "title": "Opportunity Cost",
        "description":
        "Every choice involves giving something else up. Understanding tradeoffs improves decision quality.",
        "question":
        "What am I choosing, and what am I sacrificing%s"
    },

    {
        "category": "Decision Science",
        "title": "Long-Term Thinking",
        "description":
        "Good decisions consider consequences beyond immediate rewards or emotions.",
        "question":
        "How will this decision affect my future self%s"
    },

    # Rational Thinking

    {
        "category": "Rational Thinking",
        "title": "Facts vs Interpretation",
        "description":
        "Events and our interpretations of events are different. Separating them improves clarity.",
        "question":
        "What happened, and what story did I create about it%s"
    }

]


# =========================================================
# APP
# =========================================================
app = Flask(__name__)

app.secret_key = os.environ.get("SECRET_KEY", "rationalmind_secret_key")

CREATOR_USERNAME = "Koki Wakita".strip().lower()

@app.context_processor
def inject_creator_status():
    username = session.get("username", "").strip().lower()

    return {
        "is_creator": username == CREATOR_USERNAME
    }

# =========================================================
# DATABASE
# =========================================================

def init_db():

    connection = get_db()

    try:

        # -----------------------------------------------------
        # USERS
        # -----------------------------------------------------

        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                username TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL
            )
        """)


        # -----------------------------------------------------
        # REFLECTIONS
        # -----------------------------------------------------

        connection.execute("""
            CREATE TABLE IF NOT EXISTS reflections (
                id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                user_id INTEGER,
                situation TEXT,
                emotion TEXT,
                intensity TEXT,
                thought TEXT,
                evidence TEXT,
                alternative TEXT,
                response TEXT,
                insights TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


        # -----------------------------------------------------
        # DECISIONS
        # -----------------------------------------------------

        connection.execute("""
            CREATE TABLE IF NOT EXISTS decisions (
                id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                user_id INTEGER,
                situation TEXT,
                goal TEXT,
                facts TEXT,
                assumptions TEXT,
                option_a TEXT,
                benefits_a TEXT,
                drawbacks_a TEXT,
                option_b TEXT,
                benefits_b TEXT,
                drawbacks_b TEXT,
                short_term TEXT,
                long_term TEXT,
                decision_choice TEXT,
                reasoning TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


        # -----------------------------------------------------
        # FEEDBACK
        # -----------------------------------------------------

        connection.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                user_id INTEGER,
                reflection_id INTEGER,
                rating INTEGER NOT NULL,
                comment TEXT,
                after_emotion TEXT,
                after_intensity INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


        # =====================================================
        # POSTGRESQL MIGRATIONS
        # =====================================================

        # -----------------------------------------------------
        # FEEDBACK MIGRATION
        # -----------------------------------------------------

        connection.execute("""
            ALTER TABLE feedback
            ADD COLUMN IF NOT EXISTS reflection_id INTEGER
        """)

        connection.execute("""
            ALTER TABLE feedback
            ADD COLUMN IF NOT EXISTS after_emotion TEXT
        """)

        connection.execute("""
            ALTER TABLE feedback
            ADD COLUMN IF NOT EXISTS after_intensity INTEGER
        """)


        # -----------------------------------------------------
        # ANALYSIS COLUMNS
        # -----------------------------------------------------

        connection.execute("""
            ALTER TABLE reflections
            ADD COLUMN IF NOT EXISTS analysis TEXT
        """)

        connection.execute("""
            ALTER TABLE decisions
            ADD COLUMN IF NOT EXISTS analysis TEXT
        """)


        # -----------------------------------------------------
        # COMMIT
        # -----------------------------------------------------

        connection.commit()


    except Exception:

        connection.rollback()
        raise


    finally:

        connection.close()

# =========================================================
# USER CONTEXT
# =========================================================

@app.context_processor
def inject_user():

    return {
        "logged_in": "user_id" in session,
        "username": session.get("username")
    }
@app.template_filter("illinois_time")
def illinois_time_filter(timestamp):

    return convert_to_illinois_time(timestamp)

# =====================================================
# RATIONALMIND CONTENT-AWARE ANALYSIS ENGINE
# =====================================================

import re


# =====================================================
# HELPER FUNCTIONS
# =====================================================

def clean_text(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def first_sentence(text, max_length=140):
    text = clean_text(text)

    if not text:
        return ""

    sentences = re.split(r"(?<=[.!?])\s+", text)

    result = sentences[0].strip()

    if len(result) > max_length:
        result = result[:max_length].rsplit(" ", 1)[0] + "..."

    return result


def keywords(text):
    text = clean_text(text).lower()

    words = re.findall(r"\b[a-zA-Z]{4,}\b", text)

    stop_words = {
        "that", "this", "with", "from", "have",
        "because", "about", "there", "their",
        "would", "could", "should", "which",
        "what", "when", "where", "while",
        "into", "just", "really", "very",
        "they", "them", "then", "than",
        "some", "more", "also", "been",
        "were", "will", "your", "you",
        "feel", "felt", "think", "thought"
    }

    return [
        word for word in words
        if word not in stop_words
    ]


def shared_keywords(text1, text2):
    words1 = set(keywords(text1))
    words2 = set(keywords(text2))

    return list(words1.intersection(words2))


def contains_any(text, phrases):
    text = clean_text(text).lower()

    return any(
        phrase.lower() in text
        for phrase in phrases
    )
# =====================================================
# CREATE SHORT HISTORY SUMMARY
# =====================================================

def make_analysis_summary(
    analysis,
    max_length=250
):

    if not analysis:
        return ""

    analysis = str(
        analysis
    ).strip()

    if len(analysis) <= max_length:
        return analysis

    summary = analysis[
        :max_length
    ]

    # Avoid cutting a word in half.
    summary = summary.rsplit(
        " ",
        1
    )[0]

    return summary + "..."

# =====================================================
# RATIONALMIND REFLECTION ANALYSIS
# =====================================================

def analyze_reflection(reflection):

    import re

    analysis = []

    # =================================================
    # GET USER RESPONSES
    # =================================================

    situation = clean_text(
        reflection.get("situation")
    )

    emotion = clean_text(
        reflection.get("emotion")
    )

    intensity = reflection.get(
        "intensity"
    )

    thought = clean_text(
        reflection.get("thought")
    )

    evidence = clean_text(
        reflection.get("evidence")
    )

    alternative = clean_text(
        reflection.get("alternative")
    )

    response = clean_text(
        reflection.get("response")
    )

    insights = clean_text(
        reflection.get("insights")
    )


    # =================================================
    # SAFE INTENSITY
    # =================================================

    try:
        intensity_value = abs(
            int(intensity)
        )
    except (TypeError, ValueError):
        intensity_value = 0


    # =================================================
    # NORMALIZE TEXT
    # =================================================

    situation_lower = situation.lower()
    emotion_lower = emotion.lower()
    thought_lower = thought.lower()
    evidence_lower = evidence.lower()
    alternative_lower = alternative.lower()
    response_lower = response.lower()
    insights_lower = insights.lower()


    # =================================================
    # HELPER: MEANINGFUL WORDS
    # =================================================

    def meaningful_words(text):

        words = re.findall(
            r"\b[a-zA-Z]{4,}\b",
            text.lower()
        )

        stop_words = {
            "this", "that", "with", "from",
            "would", "could", "should", "have",
            "about", "there", "their", "what",
            "when", "where", "which", "while",
            "because", "really", "very", "just",
            "into", "than", "then", "they",
            "them", "your", "you", "want",
            "need", "like", "more", "less",
            "feel", "felt", "think", "thought",
            "situation", "something"
        }

        return [
            word
            for word in words
            if word not in stop_words
        ]


    # =================================================
    # 1. SITUATION → EMOTION
    # =================================================

    if situation and emotion:

        situation_summary = first_sentence(
            situation,
            160
        )

        if intensity_value >= 4:

            analysis.append(
                f"Emotional signal: your response to "
                f"\"{situation_summary}\" was relatively "
                f"strong at {intensity_value}/5. When an "
                f"emotion is this intense, the feeling can "
                f"make one interpretation of the situation "
                f"feel especially convincing. Separating the "
                f"emotion from the conclusion attached to it "
                f"is therefore particularly useful here."
            )

        elif intensity_value == 3:

            analysis.append(
                f"Emotional signal: you described feeling "
                f"{emotion_lower} at {intensity_value}/5. "
                f"The emotion appears significant enough to "
                f"affect your interpretation, but there is "
                f"also room to examine the situation before "
                f"letting the reaction determine the response."
            )

        elif intensity_value > 0:

            analysis.append(
                f"Emotional signal: you reported "
                f"{emotion_lower} at {intensity_value}/5. "
                f"Because the intensity was relatively low, "
                f"you have useful space to examine what the "
                f"event actually means rather than treating "
                f"the emotional reaction as the conclusion."
            )

        else:

            analysis.append(
                f"Emotional signal: you identified "
                f"{emotion_lower} in response to the "
                f"situation. The important analytical step "
                f"is determining what the emotion is reacting "
                f"to and whether that interpretation is "
                f"supported by the available information."
            )


    # =================================================
    # 2. THOUGHT → INTERPRETATION
    # =================================================

    if thought:

        analysis.append(
            f"Interpretation: your mind appears to be making "
            f"the situation mean \"{first_sentence(thought)}\". "
            f"This is an interpretation rather than the event "
            f"itself, which means it can be examined against "
            f"the evidence before being treated as certain."
        )


    # =================================================
    # 3. CERTAINTY / COGNITIVE PATTERN CHECK
    # =================================================

    certainty_words = [
        "always",
        "never",
        "everyone",
        "nobody",
        "obviously",
        "definitely",
        "clearly",
        "must",
        "certainly",
        "has to",
        "will"
    ]

    uncertainty_words = [
        "maybe",
        "perhaps",
        "might",
        "could",
        "probably",
        "possibly",
        "i think",
        "i feel like",
        "seems"
    ]


    certainty_hits = [
        word
        for word in certainty_words
        if word in thought_lower
    ]

    uncertainty_hits = [
        word
        for word in uncertainty_words
        if word in thought_lower
    ]


    if certainty_hits:

        analysis.append(
            f"Possible certainty bias: the thought uses "
            f"language such as \"{certainty_hits[0]}\". "
            f"That does not make the interpretation wrong, "
            f"but it raises an important question: does the "
            f"evidence justify that level of certainty, or "
            f"is the mind filling in information that is still unknown?"
        )

    elif uncertainty_hits:

        analysis.append(
            f"Uncertainty awareness: your wording includes "
            f"\"{uncertainty_hits[0]}\" rather than presenting "
            f"the interpretation as a fact. That leaves room "
            f"for the evidence to change your conclusion."
        )


    # =================================================
    # 4. CHECK FOR COMMON THINKING PATTERNS
    # =================================================

    if (
        ("always" in thought_lower or
         "never" in thought_lower)
        and situation
    ):

        analysis.append(
            "Pattern to examine: your wording moves from "
            "this particular event toward a broad statement. "
            "That can make one experience appear to represent "
            "a much larger pattern than the evidence may actually establish."
        )


    if (
        ("they think" in thought_lower or
         "they must" in thought_lower or
         "they don't like" in thought_lower or
         "they hate" in thought_lower)
    ):

        analysis.append(
            "Possible assumption: part of your interpretation "
            "depends on knowing what another person thinks or "
            "intends. Their behavior may be observable, but "
            "their internal reasoning is less certain unless "
            "you have direct evidence for it."
        )


    if (
        "i am" in thought_lower
        or "i'm" in thought_lower
    ):

        identity_terms = [
            "failure",
            "stupid",
            "bad",
            "useless",
            "loser",
            "weak",
            "terrible",
            "not good enough"
        ]

        if any(
            term in thought_lower
            for term in identity_terms
        ):

            analysis.append(
                "Pattern to examine: your thought appears to "
                "connect a specific event with a broader judgment "
                "about yourself. A single outcome can provide "
                "information about an action or situation without "
                "necessarily defining your overall ability or identity."
            )


    # =================================================
    # 5. EVIDENCE ANALYSIS
    # =================================================

    if evidence:

        thought_words = set(
            meaningful_words(thought)
        )

        evidence_words = set(
            meaningful_words(evidence)
        )

        overlap = list(
            thought_words.intersection(
                evidence_words
            )
        )

        observation_markers = [
            "saw",
            "heard",
            "said",
            "happened",
            "told",
            "received",
            "sent",
            "did",
            "was",
            "were"
        ]

        observation_count = sum(
            1
            for word in observation_markers
            if word in evidence_lower
        )


        if overlap and observation_count >= 1:

            terms = ", ".join(
                overlap[:4]
            )

            analysis.append(
                f"Evidence check: your evidence contains "
                f"observable details connected to "
                f"{terms}. That gives your interpretation "
                f"some grounding, although the evidence may "
                f"support the event itself without proving "
                f"every conclusion you drew from it."
            )

        elif observation_count >= 2:

            analysis.append(
                "Evidence check: you identified several "
                "observable details rather than relying only "
                "on how the situation felt. Those details give "
                "you a stronger basis for testing the interpretation."
            )

        elif len(evidence) > 120:

            analysis.append(
                "Evidence check: you provided substantial "
                "context. The useful distinction here is between "
                "what you directly observed and what you inferred "
                "from those observations."
            )

        else:

            analysis.append(
                "Evidence check: your evidence provides some "
                "support, but the connection between the facts "
                "and the conclusion could be examined more closely."
            )

    else:

        analysis.append(
            "Evidence gap: your interpretation is not accompanied "
            "by much concrete evidence. That does not make the "
            "thought incorrect, but it means uncertainty should "
            "carry more weight before treating the conclusion as established."
        )


    # =================================================
    # 6. ALTERNATIVE PERSPECTIVE
    # =================================================

    if alternative:

        original_words = set(
            meaningful_words(thought)
        )

        alternative_words = set(
            meaningful_words(alternative)
        )

        new_ideas = list(
            alternative_words - original_words
        )

        if new_ideas:

            ideas = ", ".join(
                new_ideas[:4]
            )

            analysis.append(
                f"Perspective shift: your alternative explanation "
                f"introduces different ideas around {ideas}. "
                f"That matters because it creates a genuine competing "
                f"interpretation rather than simply restating the first one."
            )

        else:

            analysis.append(
                "Perspective shift: you considered another explanation, "
                "although it remains close to your original interpretation. "
                "A stronger test would be to consider a possibility that "
                "could meaningfully change your conclusion."
            )

    else:

        analysis.append(
            "Perspective gap: your reflection does not contain a clear "
            "alternative explanation yet. Asking what else could produce "
            "the same event can help test whether your first interpretation "
            "is the only one that fits."
        )


    # =================================================
    # 7. RESPONSE / CONTROL
    # =================================================

    response_control_words = [
        "i can",
        "i will",
        "i should",
        "i need to",
        "i choose",
        "focus on",
        "communicate",
        "ask",
        "wait",
        "prepare",
        "practice",
        "learn",
        "improve",
        "control",
        "accept"
    ]

    external_control_words = [
        "they need to",
        "they should",
        "they have to",
        "make them",
        "change them",
        "if they would"
    ]


    control_hits = [
        word
        for word in response_control_words
        if word in response_lower
    ]

    external_hits = [
        word
        for word in external_control_words
        if word in response_lower
    ]


    if control_hits and not external_hits:

        analysis.append(
            f"Response analysis: your planned response "
            f"\"{first_sentence(response)}\" is centered mainly "
            f"on something within your control. That makes the "
            f"reflection actionable rather than leaving the outcome "
            f"entirely dependent on changing the situation."
        )

    elif external_hits:

        analysis.append(
            "Control analysis: part of your response depends on "
            "another person's behavior. It may help to separate "
            "what you hope they will do from what you can choose "
            "to do regardless of their reaction."
        )

    elif response:

        analysis.append(
            f"Response analysis: you identified a concrete response "
            f"— \"{first_sentence(response)}\". The strongest version "
            f"of that response is the part you can still carry out "
            f"even if the situation develops differently than expected."
        )


    # =================================================
    # 8. INSIGHT / GROWTH
    # =================================================

    if insights:

        insight_words = set(
            meaningful_words(insights)
        )

        thought_words = set(
            meaningful_words(thought)
        )

        new_insight_words = list(
            insight_words - thought_words
        )

        future_markers = [
            "next time",
            "future",
            "going forward",
            "in the future",
            "learned",
            "realized",
            "now i know"
        ]


        if new_insight_words:

            concepts = ", ".join(
                new_insight_words[:4]
            )

            analysis.append(
                f"Growth signal: your insight introduces ideas "
                f"around {concepts} that were not central to the "
                f"original thought. That suggests the reflection "
                f"changed or expanded your perspective rather than "
                f"simply repeating the event."
            )

        elif any(
            marker in insights_lower
            for marker in future_markers
        ):

            analysis.append(
                "Growth signal: your takeaway connects the current "
                "experience to future behavior. That gives the "
                "reflection value beyond this single situation."
            )

        else:

            analysis.append(
                "Growth signal: you ended the reflection with a "
                "specific takeaway. Its long-term value will come "
                "from recognizing whether the same pattern appears "
                "again in another situation."
            )


    # =================================================
    # 9. CROSS-SECTION CONTRADICTION CHECK
    # =================================================

    if thought and response:

        thought_control = any(
            word in thought_lower
            for word in [
                "they",
                "everyone",
                "nothing",
                "can't",
                "cannot"
            ]
        )

        response_control = any(
            word in response_lower
            for word in response_control_words
        )

        if thought_control and response_control:

            analysis.append(
                "Interesting tension: your thought contains elements "
                "that place significant weight on external circumstances, "
                "while your response shifts toward something you can "
                "personally control. That is a meaningful movement from "
                "interpretation toward agency."
            )


    # =================================================
    # 10. PERSONALIZED FINAL SYNTHESIS
    # =================================================

    thought_summary = first_sentence(
        thought,
        120
    )

    response_summary = first_sentence(
        response,
        120
    )


    if thought and evidence and response:

        analysis.append(
            f"Overall: your reflection moves from the interpretation "
            f"\"{thought_summary}\" toward the response "
            f"\"{response_summary}\". The most important reasoning "
            f"step is checking whether the evidence supports the "
            f"interpretation at the same level of certainty before "
            f"letting the interpretation determine your response."
        )

    elif thought and response:

        analysis.append(
            f"Overall: you moved from the thought "
            f"\"{thought_summary}\" toward a deliberate response. "
            f"The main opportunity is to strengthen the evidence "
            f"between those two stages so the response is based on "
            f"what you know rather than only what you fear or expect."
        )

    elif thought and evidence:

        analysis.append(
            f"Overall: you identified the interpretation "
            f"\"{thought_summary}\" and compared it with evidence. "
            f"The key question is whether that evidence supports "
            f"the full interpretation or only part of it."
        )

    else:

        analysis.append(
            "Overall: the reflection creates some distance between "
            "the event and your immediate reaction. The more clearly "
            "you distinguish what happened, what you concluded, and "
            "what you can control, the more useful the reflection becomes."
        )


    return analysis
# # =====================================================
# RATIONALMIND DECISION ANALYSIS
# =====================================================

def analyze_decision(decision):

    import re

    analysis = []

    # =================================================
    # GET CURRENT USER RESPONSES
    # =================================================

    situation = clean_text(
        decision.get("situation")
    )

    option_a = clean_text(
        decision.get("option_a")
    )

    option_b = clean_text(
        decision.get("option_b")
    )

    goal = clean_text(
        decision.get("goal")
    )

    priorities = clean_text(
        decision.get("priorities")
    )

    choice = clean_text(
        decision.get("decision_choice")
    )

    reasoning = clean_text(
        decision.get("reasoning")
    )


    # =================================================
    # FALLBACK
    # =================================================

    if not priorities and goal:

        if goal.lower().startswith("priorities:"):

            priorities = goal[
                len("priorities:"):
            ].strip()

        else:

            priorities = goal


    # =================================================
    # NORMALIZED TEXT
    # =================================================

    situation_lower = situation.lower()
    option_a_lower = option_a.lower()
    option_b_lower = option_b.lower()
    priorities_lower = priorities.lower()
    choice_lower = choice.lower()
    reasoning_lower = reasoning.lower()


    # =================================================
    # HELPER: EXTRACT MEANINGFUL WORDS
    # =================================================

    def meaningful_words(text):

        words = re.findall(
            r"\b[a-zA-Z]{4,}\b",
            text.lower()
        )

        stop_words = {
            "this", "that", "with", "from",
            "would", "could", "should", "have",
            "about", "there", "their", "what",
            "when", "where", "which", "while",
            "because", "really", "very", "just",
            "into", "than", "then", "they",
            "them", "your", "you", "want",
            "need", "like", "more", "less",
            "option", "choice"
        }

        return [
            word
            for word in words
            if word not in stop_words
        ]


    # =================================================
    # 1. WHAT THE DECISION IS REALLY ABOUT
    # =================================================

    situation_words = set(
        meaningful_words(situation)
    )

    reasoning_words = set(
        meaningful_words(reasoning)
    )

    core_overlap = list(
        situation_words.intersection(
            reasoning_words
        )
    )

    if situation and reasoning:

        if core_overlap:

            core_terms = ", ".join(
                core_overlap[:4]
            )

            analysis.append(
                f"Core of the decision: your reasoning keeps returning "
                f"to {core_terms}. That suggests the decision is not "
                f"simply about choosing between two options; those "
                f"considerations appear to be driving what makes one "
                f"option more attractive to you."
            )

        else:

            analysis.append(
                "Core of the decision: the situation and your reasoning "
                "focus on somewhat different ideas. That may mean an "
                "important motivation behind the choice is not fully "
                "captured in the way the decision was initially framed."
            )


    # =================================================
    # 2. PRIORITY ANALYSIS
    # =================================================

    priority_list = [
        item.strip().lower()
        for item in priorities.split(",")
        if item.strip()
    ]

    priority_labels = []

    priority_map = {
        "goals": "your broader goals",
        "time": "your available time",
        "cost": "the financial or resource cost",
        "risk": "the level of risk or uncertainty",
        "people affected": "the effect on other people",
        "long-term impact": "the longer-term consequences"
    }

    for priority in priority_list:

        if priority in priority_map:

            priority_labels.append(
                priority_map[priority]
            )

        else:

            priority_labels.append(
                priority
            )


    if priority_labels:

        if len(priority_labels) == 1:

            analysis.append(
                "Priority: your decision is being judged primarily "
                f"through {priority_labels[0]}. That gives you a clear "
                "criterion, but it also means other consequences may "
                "receive less weight."
            )

        elif len(priority_labels) == 2:

            analysis.append(
                "Priority: you are balancing "
                f"{priority_labels[0]} and {priority_labels[1]}. "
                "The decision therefore involves a genuine tension "
                "between two things you value."
            )

        else:

            analysis.append(
                "Priority: you are balancing several considerations, "
                f"especially {', '.join(priority_labels[:3])}. "
                "This makes the decision more multidimensional than "
                "simply choosing the option you prefer."
            )


    # =================================================
    # 3. OPTION DIFFERENCE
    # =================================================

    a_words = set(
        meaningful_words(option_a)
    )

    b_words = set(
        meaningful_words(option_b)
    )

    a_unique = list(
        a_words - b_words
    )

    b_unique = list(
        b_words - a_words
    )


    if option_a and option_b:

        if a_unique and b_unique:

            a_terms = ", ".join(
                a_unique[:3]
            )

            b_terms = ", ".join(
                b_unique[:3]
            )

            analysis.append(
                f"Option contrast: your descriptions emphasize "
                f"different features. Option A is associated more with "
                f"{a_terms}, while Option B is associated more with "
                f"{b_terms}. That difference is likely more informative "
                "than the option names themselves."
            )

        else:

            analysis.append(
                "Option contrast: the two choices are described in fairly "
                "similar terms. That may mean the real distinction lies "
                "more in the consequences of each choice than in the "
                "options themselves."
            )


    # =================================================
    # 4. POSSIBLE ASSUMPTION
    # =================================================

    assumption_markers = [
        "will",
        "won't",
        "definitely",
        "obviously",
        "always",
        "never",
        "guaranteed",
        "certain",
        "sure",
        "have to",
        "must",
        "can't",
        "cannot"
    ]

    assumption_hits = [
        word
        for word in assumption_markers
        if word in reasoning_lower
    ]


    if assumption_hits:

        analysis.append(
            "Possible assumption: your reasoning uses fairly certain "
            f"language such as '{assumption_hits[0]}'. Because the "
            "decision concerns future outcomes, it may be useful to "
            "ask whether that prediction is actually known or whether "
            "it is an expectation."
        )

    else:

        uncertainty_markers = [
            "might",
            "maybe",
            "could",
            "probably",
            "likely",
            "if",
            "unless",
            "depends"
        ]

        uncertainty_hits = [
            word
            for word in uncertainty_markers
            if word in reasoning_lower
        ]

        if uncertainty_hits:

            analysis.append(
                "Possible uncertainty: your reasoning openly uses "
                f"language such as '{uncertainty_hits[0]}'. "
                "That is useful because it recognizes that at least "
                "part of the decision depends on something you cannot "
                "know with certainty."
            )

        else:

            analysis.append(
                "Possible assumption: your reasoning leaves relatively "
                "little uncertainty explicit. That makes it worth "
                "checking whether any expected outcome has been treated "
                "as more certain than the available information allows."
            )


    # =================================================
    # 5. CHOICE VS PRIORITIES
    # =================================================

    if choice and priorities:

        choice_words = set(
            meaningful_words(choice)
        )

        priority_words = set(
            meaningful_words(priorities)
        )

        priority_connection = list(
            choice_words.intersection(
                priority_words
            )
        )

        # Explicit priority names
        explicit_priority_in_reasoning = [
            priority
            for priority in priority_list
            if priority in reasoning_lower
        ]


        if explicit_priority_in_reasoning:

            analysis.append(
                "Priority alignment: your reasoning explicitly returns "
                f"to {', '.join(explicit_priority_in_reasoning[:3])}. "
                "That creates a clear connection between what you said "
                "matters and the choice you made."
            )

        elif priority_connection:

            connected = ", ".join(
                priority_connection[:3]
            )

            analysis.append(
                f"Priority alignment: your reasoning connects with "
                f"{connected}, suggesting that at least part of your "
                "choice is grounded in the criteria you selected."
            )

        else:

            analysis.append(
                "Priority alignment: your final choice and selected "
                "priorities are not strongly connected in the wording. "
                "That does not make the choice irrational, but it raises "
                "a useful question: is another priority influencing you "
                "more than the one you consciously selected?"
            )


    # =================================================
    # 6. CHOICE VS REASONING
    # =================================================

    if choice and reasoning:

        choice_tokens = set(
            meaningful_words(choice)
        )

        reasoning_tokens = set(
            meaningful_words(reasoning)
        )

        choice_overlap = list(
            choice_tokens.intersection(
                reasoning_tokens
            )
        )


        if choice_overlap:

            concepts = ", ".join(
                choice_overlap[:4]
            )

            analysis.append(
                f"Reasoning consistency: your explanation connects "
                f"your final choice to ideas around {concepts}. "
                "That makes the conclusion easier to trace back to "
                "your stated reasoning."
            )

        else:

            analysis.append(
                "Reasoning consistency: your explanation does not share "
                "many of the same concepts as the final choice. That "
                "suggests there may be an important reason behind the "
                "decision that you have not fully articulated."
            )


    # =================================================
    # 7. SHORT-TERM CONSEQUENCE
    # =================================================

    short_term_words = [
        "now",
        "today",
        "immediate",
        "quick",
        "soon",
        "right away",
        "currently",
        "easier",
        "faster",
        "convenient",
        "temporary"
    ]

    short_term_hits = [
        word
        for word in short_term_words
        if word in reasoning_lower
    ]


    if short_term_hits:

        analysis.append(
            "Short-term consideration: your reasoning appears to give "
            f"weight to {short_term_hits[0]} outcomes. That may explain "
            "part of the option's immediate appeal, but those benefits "
            "should be compared with what the choice creates later."
        )

    else:

        analysis.append(
            "Short-term consideration: your reasoning does not strongly "
            "emphasize immediate effects. That makes it worth checking "
            "whether the near-term cost or benefit of the choice has "
            "received enough attention."
        )


    # =================================================
    # 8. LONG-TERM CONSEQUENCE
    # =================================================

    long_term_words = [
        "future",
        "later",
        "eventually",
        "long term",
        "years",
        "months",
        "career",
        "growth",
        "experience",
        "opportunity",
        "future self"
    ]

    long_term_hits = [
        word
        for word in long_term_words
        if word in reasoning_lower
    ]


    if long_term_hits:

        analysis.append(
            "Long-term consideration: your reasoning points toward "
            f"{long_term_hits[0]} effects. This suggests the decision "
            "is being evaluated partly by where it could lead rather "
            "than only by what happens immediately."
        )

    else:

        analysis.append(
            "Long-term consideration: longer-range consequences are "
            "not prominent in your reasoning. A useful test is whether "
            "your preferred option would still look attractive several "
            "months or years from now."
        )


    # =================================================
    # 9. PERSPECTIVE SHIFT
    # =================================================

    perspective_words = [
        "they",
        "them",
        "friend",
        "family",
        "teacher",
        "parent",
        "team",
        "customer",
        "other",
        "people",
        "someone",
        "everyone"
    ]

    perspective_hits = [
        word
        for word in perspective_words
        if word in situation_lower
        or word in reasoning_lower
    ]


    if perspective_hits:

        analysis.append(
            "Other perspective: your decision affects or involves "
            "other people, so the outcome may look different from "
            "their point of view. Considering what the decision costs "
            "or provides for them could reveal a tradeoff that is less "
            "visible from your own perspective."
        )

    else:

        future_perspective = (
            "future" in reasoning_lower
            or "later" in reasoning_lower
            or "long term" in reasoning_lower
        )

        if future_perspective:

            analysis.append(
                "Alternative perspective: your reasoning already "
                "considers your future situation. Looking at the "
                "decision from the perspective of your future self "
                "can help test whether the current preference remains "
                "valuable once the immediate pressure disappears."
            )

        else:

            analysis.append(
                "Alternative perspective: consider how the decision "
                "would look if you temporarily set aside your current "
                "preference and evaluated each option as though you "
                "had no emotional attachment to either one."
            )


    # =================================================
    # 10. TRADEOFF
    # =================================================

    tradeoff_markers = [
        "but",
        "however",
        "although",
        "instead",
        "while",
        "versus",
        "cost",
        "risk",
        "sacrifice",
        "give up",
        "lose",
        "gain"
    ]

    tradeoff_hits = [
        word
        for word in tradeoff_markers
        if word in reasoning_lower
    ]


    if tradeoff_hits:

        analysis.append(
            "Core tradeoff: your reasoning recognizes competing "
            "considerations rather than presenting the choice as "
            "entirely positive or negative. The important question "
            "is which side of that tradeoff matters more given your "
            "selected priorities."
        )

    else:

        analysis.append(
            "Core tradeoff: the reasoning does not explicitly identify "
            "what you are giving up by choosing your preferred option. "
            "Every meaningful choice has an opportunity cost, so the "
            "sacrificed alternative is worth making visible."
        )


    # =================================================
    # 11. DECISION REVERSIBILITY
    # =================================================

    reversible_words = [
        "try",
        "test",
        "temporary",
        "switch",
        "later",
        "change",
        "return",
        "quit",
        "start"
    ]

    if contains_any(
        situation,
        reversible_words
    ):

        analysis.append(
            "Reversibility: your situation appears to leave at least "
            "some room to change course. That can reduce the cost of "
            "uncertainty because the decision may not have to be permanent."
        )

    else:

        analysis.append(
            "Reversibility: it is unclear from your reasoning how easy "
            "it would be to change course later. If the choice is difficult "
            "to reverse, uncertainty deserves more weight before committing."
        )


    # =================================================
    # 12. FINAL TAKEAWAY
    # =================================================

    if priority_labels:

        main_priority = priority_labels[0]

        analysis.append(
            f"Takeaway: the most important test for this decision is "
            f"whether your final choice actually advances {main_priority} "
            "better than the alternative while accounting for the "
            "uncertainties you identified."
        )

    else:

        analysis.append(
            "Takeaway: before treating the decision as settled, identify "
            "the single consideration that would most change your mind "
            "if new information appeared."
        )


    return analysis

# =====================================================
# SELECT REFLECTION ANALYSIS
# =====================================================

def select_reflection_analysis(analysis):

    """
    Keep the COMPLETE fallback reflection analysis.

    The old version selected only four sections.
    This version keeps every valid section.
    """

    if not analysis:
        return []

    if isinstance(analysis, str):
        return [analysis]

    return [
        insight
        for insight in analysis
        if insight and str(insight).strip()
    ]


# =====================================================
# SELECT DECISION ANALYSIS
# =====================================================

def select_decision_analysis(analysis):

    """
    Keep the COMPLETE fallback decision analysis.

    The old version selected only four sections.
    This version keeps every valid section.
    """

    if not analysis:
        return []

    if isinstance(analysis, str):
        return [analysis]

    return [
        insight
        for insight in analysis
        if insight and str(insight).strip()
    ]


# =====================================================
# REFLECTION AI ANALYSIS
# =====================================================

def generate_reflection_ai_analysis(reflection):

    system_prompt = """
You are the analysis engine inside RationalMind.

RationalMind is NOT a chatbot.

Do not have a conversation with the user.
Do not ask follow-up questions.
Do not diagnose the user.
Do not tell the user what they must do.
Do not invent facts.
Do not give generic praise.
Do not simply repeat the user's answers.

Your job is to analyze the user's actual reflection carefully
and specifically.

The reflection framework is:

Situation
Emotion
Intensity
Thought
Evidence
Alternative Perspective
Response
Insight

Analyze the relationships between these parts.

Consider, when supported by the user's writing:

- what the emotion appears connected to
- the difference between the event and the interpretation
- assumptions
- uncertainty
- whether the evidence supports the interpretation
- possible thinking patterns
- alternative explanations
- what is within the user's control
- what is outside the user's control
- what the response reveals
- what the reflection suggests the user learned
- tension or inconsistency between different parts of the reflection
- whether the user's conclusion follows from the evidence
- what could reasonably be viewed differently

Do NOT force every category into the analysis.

Do NOT invent motives, facts, events, or feelings.

Do NOT diagnose the user.

Do NOT criticize the user.

Only make observations supported by the reflection.

The analysis should be substantive and specific.
Do not intentionally make it extremely short.

Use clear section headings.

Use these sections when relevant:

WHAT STANDS OUT

Explain the most important pattern or relationship
between the situation, emotion, thought, evidence,
response, and insight.

POSSIBLE BLIND SPOT

Identify an assumption, interpretation, uncertainty,
or thinking pattern that may deserve examination.
Only include this when there is a meaningful point.

EVIDENCE AND REASONING

Analyze whether the evidence supports the user's
interpretation and distinguish observations from
conclusions.

THINKING PATTERN

Identify a potentially relevant reasoning pattern
when the wording actually supports one.

ALTERNATIVE PERSPECTIVE

Present another reasonable way of understanding
the situation without dismissing the user's
original perspective.

RESPONSE AND CONTROL

Analyze the user's response and distinguish what
was controllable from what was not.

INSIGHT AND GROWTH

Explain what the reflection suggests the user
learned or could learn from the experience.

TENSION OR CONNECTION

Point out an important connection, contradiction,
or change between different parts of the reflection
when one exists.

OVERALL TAKEAWAY

Give a concise synthesis of the most important
reasoning insight.

Do not force a section when there is nothing useful
to say.

Keep the writing readable and natural.

Aim for approximately 300-500 words when the user's
reflection provides enough information to support it.
"""

    user_prompt = f"""
Analyze this reflection.

Situation:
{reflection.get("situation", "")}

Emotion:
{reflection.get("emotion", "")}

Intensity:
{reflection.get("intensity", "")}

Thought:
{reflection.get("thought", "")}

Evidence:
{reflection.get("evidence", "")}

Alternative Perspective:
{reflection.get("alternative", "")}

Response:
{reflection.get("response", "")}

Insight:
{reflection.get("insights", "")}
"""

    return generate_ai_analysis(
        system_prompt,
        user_prompt
    )


# =====================================================
# DECISION AI ANALYSIS
# =====================================================

def generate_decision_ai_analysis(decision):

    system_prompt = """
You are the decision-analysis engine inside RationalMind.

RationalMind is NOT a chatbot.

Do not have a conversation with the user.
Do not ask follow-up questions.
Do not tell the user which option to choose.
Do not pretend to know future outcomes with certainty.
Do not invent information.
Do not criticize the user.
Do not simply repeat the user's answers.

Your job is to analyze the actual decision the user
described.

The RationalMind decision framework is:

Decision
Option A
Option B
What Matters Most
Choice
Reasoning

Analyze the relationships between these parts.

Consider, when supported by the user's writing:

- the real issue behind the decision
- the central tradeoff
- priorities
- goal alignment
- differences between the options
- assumptions
- uncertainty
- whether the choice is consistent with stated priorities
- whether the reasoning supports the choice
- short-term consequences
- long-term consequences
- opportunity cost
- reversibility
- alternative perspectives
- what information could reasonably change the decision

Do NOT force every category into the analysis.

Do NOT invent consequences that are not reasonably supported
by the information provided.

Do NOT automatically agree with the user's choice.

Do NOT tell the user which option they should choose.

Do NOT criticize the user.

Only make observations supported by the decision.

The analysis should be substantive and specific.
Do not intentionally make it extremely short.

Use clear section headings.

Use these sections when relevant:

CORE TRADEOFF

Explain what the decision is fundamentally balancing.

PRIORITIES

Analyze what the user says matters most and how those
priorities affect the decision.

OPTION CONTRAST

Explain the meaningful difference between Option A
and Option B based on the user's descriptions.

POSSIBLE ASSUMPTION

Identify an important assumption or prediction in
the reasoning when one exists.

PRIORITIES VS. CHOICE

Analyze whether the final choice appears consistent
with the priorities the user identified.

REASONING

Examine whether the reasoning supports the choice
and whether any important part of the reasoning
appears incomplete.

SHORT-TERM VS. LONG-TERM

Compare the relevant short-term and long-term
considerations supported by the user's information.

OPPORTUNITY COST

Explain what is given up by choosing one option
over the other.

ANOTHER PERSPECTIVE

Present another reasonable way to view the decision.

REVERSIBILITY AND UNCERTAINTY

Discuss whether the decision can be changed later
and what uncertainty remains.

OVERALL TAKEAWAY

Give a concise synthesis of the most important
reasoning insight.

Do not force a section when there is nothing useful
to say.

Keep the writing readable and natural.

Aim for approximately 300-500 words when enough
information is available.
"""

    user_prompt = f"""
Analyze this decision.

Decision:
{decision.get("situation", "")}

Option A:
{decision.get("option_a", "")}

Option B:
{decision.get("option_b", "")}

What Matters Most:
{decision.get("priorities", "")}

Choice:
{decision.get("decision_choice", "")}

Reasoning:
{decision.get("reasoning", "")}
"""

    return generate_ai_analysis(
        system_prompt,
        user_prompt
    )


# =====================================================
# FINAL REFLECTION ANALYSIS
# =====================================================

def get_reflection_analysis(reflection):

    # ---------------------------------------------
    # TRY HOSTED AI FIRST
    # ---------------------------------------------

    ai_result = generate_reflection_ai_analysis(
        reflection
    )

    if ai_result:

        return ai_result


    # ---------------------------------------------
    # FALLBACK TO FULL RULE-BASED ENGINE
    # ---------------------------------------------

    try:

        fallback = analyze_reflection(
            reflection
        )

        selected = select_reflection_analysis(
            fallback
        )

        if selected:

            return "\n\n".join(
                str(item)
                for item in selected
            )

    except Exception as error:

        print(
            "Reflection fallback error:",
            error
        )


    return (
        "RationalMind could not generate a full analysis "
        "for this reflection."
    )


# =====================================================
# FINAL DECISION ANALYSIS
# =====================================================

def get_decision_analysis(decision):

    # ---------------------------------------------
    # TRY HOSTED AI FIRST
    # ---------------------------------------------

    ai_result = generate_decision_ai_analysis(
        decision
    )

    if ai_result:

        return ai_result


    # ---------------------------------------------
    # FALLBACK TO FULL RULE-BASED ENGINE
    # ---------------------------------------------

    try:

        fallback = analyze_decision(
            decision
        )

        selected = select_decision_analysis(
            fallback
        )

        if selected:

            return "\n\n".join(
                str(item)
                for item in selected
            )

    except Exception as error:

        print(
            "Decision fallback error:",
            error
        )


    return (
        "RationalMind could not generate a full analysis "
        "for this decision."
    )


# =====================================================
# RATIONALMIND HOSTED AI
# =====================================================

OPENROUTER_API_URL = (
    "https://openrouter.ai/api/v1/chat/completions"
)

OPENROUTER_MODEL = "openrouter/free"


def generate_ai_analysis(
    system_prompt,
    user_prompt
):

    api_key = os.environ.get(
        "OPENROUTER_API_KEY"
    )

    if not api_key:

        print(
            "OPENROUTER_API_KEY is not configured."
        )

        return None


    try:

        response = requests.post(

            OPENROUTER_API_URL,

            headers={

                "Authorization":
                    f"Bearer {api_key}",

                "Content-Type":
                    "application/json",

                "X-Title":
                    "RationalMind"

            },

            json={

                "model":
                    OPENROUTER_MODEL,

                "messages": [

                    {
                        "role": "system",
                        "content": system_prompt
                    },

                    {
                        "role": "user",
                        "content": user_prompt
                    }

                ],

                "temperature": 0.5,

                # Increased from 900 so the model has
                # enough output space to finish the
                # complete analysis.
                "max_tokens": 1600,

                "reasoning": {
                    "effort": "low",
                    "exclude": True
                },

                "provider": {
                    "data_collection": "deny"
                }

            },

            timeout=45

        )


        # =================================================
        # HTTP ERROR
        # =================================================

        if response.status_code != 200:

            print(
                "OpenRouter error:",
                response.status_code,
                response.text
            )

            return None


        # =================================================
        # PARSE JSON
        # =================================================

        data = response.json()


        choices = data.get(
            "choices",
            []
        )


        if not choices:

            print(
                "OpenRouter returned no choices."
            )

            return None


        message = choices[0].get(
            "message",
            {}
        )


        # =================================================
        # GET ACTUAL USER-FACING CONTENT
        # =================================================

        content = message.get(
            "content"
        )


        if isinstance(
            content,
            str
        ):

            content = content.strip()

            if content:

                return content


        # =================================================
        # HANDLE STRUCTURED CONTENT
        # =================================================

        if isinstance(
            content,
            list
        ):

            parts = []


            for item in content:

                if isinstance(
                    item,
                    dict
                ):

                    text = item.get(
                        "text"
                    )

                    if text:

                        parts.append(
                            str(text)
                        )

                elif item:

                    parts.append(
                        str(item)
                    )


            combined = (
                "\n".join(parts)
            ).strip()


            if combined:

                return combined


        # =================================================
        # EMPTY CONTENT
        # =================================================

        print(
            "OpenRouter returned empty content."
        )

        print(
            "Model:",
            data.get("model")
        )

        print(
            "Finish reason:",
            choices[0].get(
                "finish_reason"
            )
        )

        return None


    except requests.RequestException as error:

        print(
            "OpenRouter connection error:",
            error
        )

        return None


    except Exception as error:

        print(
            "AI analysis error:",
            error
        )

        return None
# =========================================================
# HOME
# =========================================================

@app.route("/")
def home():

    return render_template(
        "index.html"
    )


# =========================================================
# EMOTIONAL CHECK-IN
# =========================================================

@app.route("/check-in", methods=["GET", "POST"])
def check_in():

    if "user_id" not in session:
        return redirect("/login")

    reflection = None

    if request.method == "POST":

        situation = request.form.get("situation")
        emotion = request.form.get("emotion")
        intensity = request.form.get("intensity")
        thought = request.form.get("thought")
        evidence = request.form.get("evidence")
        counter_evidence = request.form.get(
            "counter_evidence"
        )
        alternative = request.form.get("alternative")
        response = request.form.get("response")

        reflection = {
            "situation": situation,
            "emotion": emotion,
            "intensity": intensity,
            "thought": thought,
            "evidence": evidence,
            "counter_evidence": counter_evidence,
            "alternative": alternative,
            "response": response,
            "insights": analyze_reflection(
                emotion,
                thought,
                response
            )
        }

    return render_template(
        "check_in.html",
        reflection=reflection
    )


# =====================================================
# RATIONAL DECISION
# =====================================================

# =========================================================
# RATIONAL DECISION
# =========================================================

# =========================================================
# RATIONAL DECISION
# =========================================================

# =========================================================
# RATIONAL DECISION
# =========================================================

@app.route("/decision", methods=["GET", "POST"])
def decision():

    if "user_id" not in session:
        return redirect("/login")

    result = None
    message = None

    # =====================================================
    # POST
    # =====================================================

    if request.method == "POST":

        # -------------------------------------------------
        # FORM DATA
        # -------------------------------------------------

        situation = (
            request.form.get("situation") or ""
        ).strip()

        option_a = (
            request.form.get("option_a") or ""
        ).strip()

        option_b = (
            request.form.get("option_b") or ""
        ).strip()

        factors = request.form.getlist(
            "factors"
        )

        decision_choice = (
            request.form.get("decision_choice") or ""
        ).strip()

        reasoning = (
            request.form.get("reasoning") or ""
        ).strip()


        # =================================================
        # VALIDATION
        # =================================================

        if not situation:

            message = (
                "Please describe the decision you are facing."
            )

        elif not option_a:

            message = (
                "Please provide Option A."
            )

        elif not option_b:

            message = (
                "Please provide Option B."
            )

        elif not factors:

            message = (
                "Please select at least one thing "
                "that matters most."
            )

        elif not decision_choice:

            message = (
                "Please select the option you are leaning toward."
            )

        elif not reasoning:

            message = (
                "Please explain why you are leaning toward that choice."
            )


        # =================================================
        # RETURN FORM ERROR
        # =================================================

        if message:

            return render_template(
                "decision.html",
                result=None,
                message=message
            )


        # =================================================
        # PRIORITIES
        # =================================================

        priorities = ", ".join(
            factors
        )


        # =================================================
        # KEEP OLD DATABASE STRUCTURE
        # =================================================

        stored_goal = (
            "Priorities: "
            + priorities
        )


        # =================================================
        # BUILD DECISION DATA
        # =================================================

        decision_data = {

            "situation":
                situation,

            "option_a":
                option_a,

            "option_b":
                option_b,

            "priorities":
                priorities,

            "goal":
                stored_goal,

            # Legacy database fields.
            # These are no longer asked in the UI.

            "facts":
                "",

            "assumptions":
                "",

            "benefits_a":
                "",

            "drawbacks_a":
                "",

            "benefits_b":
                "",

            "drawbacks_b":
                "",

            "short_term":
                "",

            "long_term":
                "",

            "decision_choice":
                decision_choice,

            "reasoning":
                reasoning
        }


        # =================================================
        # GENERATE AI ANALYSIS ONCE
        # =================================================

        analysis = get_decision_analysis(
            decision_data
        )


        # =================================================
        # SAVE TO DATABASE
        # =================================================

        connection = get_db()

        try:

            connection.execute(
                """
                INSERT INTO decisions (
                    user_id,
                    situation,
                    goal,
                    facts,
                    assumptions,
                    option_a,
                    benefits_a,
                    drawbacks_a,
                    option_b,
                    benefits_b,
                    drawbacks_b,
                    short_term,
                    long_term,
                    decision_choice,
                    reasoning,
                    analysis
                )
                VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s
                )
                """,
                (
                    session["user_id"],

                    situation,

                    stored_goal,

                    "",

                    "",

                    option_a,

                    "",

                    "",

                    option_b,

                    "",

                    "",

                    "",

                    "",

                    decision_choice,

                    reasoning,

                    analysis
                )
            )

            connection.commit()


        except Exception:

            connection.rollback()

            raise


        finally:

            connection.close()


        # =================================================
        # RESULT FOR CURRENT PAGE
        # =================================================

        result = {

            "situation":
                situation,

            "option_a":
                option_a,

            "option_b":
                option_b,

            "factors":
                priorities,

            "decision_choice":
                decision_choice,

            "reasoning":
                reasoning,

            "analysis":
                analysis
        }


    # =====================================================
    # RENDER
    # =====================================================

    return render_template(
        "decision.html",
        result=result,
        message=message
    )
# =========================================================
# STRESS RESET
# =========================================================

@app.route("/reset")
def reset():

    if "user_id" not in session:
        return redirect("/login")

    return render_template(
        "reset.html"
    )


# =========================================================
# EXPLORE
# =========================================================

@app.route("/explore")
def explore():

    return render_template(
        "explore.html",
        lessons=lessons
    )


# =========================================================
# DAILY REFLECTION
# =========================================================

# =========================================================
# DAILY REFLECTION
# =========================================================

# =====================================================
# DAILY REFLECTION
# =====================================================

# =========================================================
# DAILY REFLECTION
# =========================================================

# =========================================================
# DAILY REFLECTION
# =========================================================

@app.route(
    "/reflection",
    methods=["GET", "POST"]
)
def reflection():

    if "user_id" not in session:
        return redirect("/login")


    connection = get_db()


    # =====================================================
    # CHECK MOST RECENT REFLECTION
    # =====================================================

    latest_reflection = connection.execute(
        """
        SELECT id
        FROM reflections
        WHERE user_id = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()


    # =====================================================
    # DETERMINE WHETHER FEEDBACK IS REQUIRED
    # =====================================================

    feedback_required = False


    if latest_reflection:

        existing_feedback = connection.execute(
            """
            SELECT id
            FROM feedback
            WHERE reflection_id = %s
            LIMIT 1
            """,
            (latest_reflection["id"],)
        ).fetchone()


        if not existing_feedback:

            feedback_required = True


    # =====================================================
    # PREVENT ANOTHER REFLECTION
    # UNTIL FEEDBACK IS SUBMITTED
    # =====================================================

    if (
        request.method == "GET"
        and feedback_required
    ):

        connection.close()

        return render_template(
            "reflection.html",
            entries=[],
            message=None,
            feedback_required=True
        )


    # =====================================================
    # POST
    # =====================================================

    if request.method == "POST":


        # -------------------------------------------------
        # EXTRA SECURITY CHECK
        # -------------------------------------------------

        latest_reflection = connection.execute(
            """
            SELECT id
            FROM reflections
            WHERE user_id = %s
            ORDER BY id DESC
            LIMIT 1
            """,
            (session["user_id"],)
        ).fetchone()


        if latest_reflection:

            existing_feedback = connection.execute(
                """
                SELECT id
                FROM feedback
                WHERE reflection_id = %s
                LIMIT 1
                """,
                (latest_reflection["id"],)
            ).fetchone()


            if not existing_feedback:

                connection.close()

                return render_template(
                    "reflection.html",
                    entries=[],
                    message=None,
                    feedback_required=True
                )


        # -------------------------------------------------
        # GET FORM DATA
        # -------------------------------------------------

        situation = (
            request.form.get(
                "situation"
            ) or ""
        ).strip()


        emotion = (
            request.form.get(
                "emotion"
            ) or ""
        ).strip()


        emotion_direction = (
            request.form.get(
                "emotion_direction"
            ) or ""
        ).strip()


        intensity = request.form.get(
            "intensity"
        )


        thought = (
            request.form.get(
                "thought"
            ) or ""
        ).strip()


        supporting_evidence = (
            request.form.get(
                "evidence"
            ) or ""
        ).strip()


        challenging_evidence = (
            request.form.get(
                "challenging_evidence"
            ) or ""
        ).strip()


        alternative = (
            request.form.get(
                "alternative"
            ) or ""
        ).strip()


        response = (
            request.form.get(
                "response"
            ) or ""
        ).strip()


        insights = (
            request.form.get(
                "insights"
            ) or ""
        ).strip()


        # =================================================
        # VALIDATION
        # =================================================

        if (
            not situation
            or not emotion
            or not thought
            or not supporting_evidence
            or not challenging_evidence
            or not alternative
            or not response
            or not insights
        ):

            connection.close()

            return render_template(
                "reflection.html",
                entries=[],
                message=(
                    "Please complete all reflection questions."
                ),
                feedback_required=False
            )


        # =================================================
        # VALIDATE INTENSITY
        # =================================================

        try:

            intensity = int(
                intensity
            )

        except (
            TypeError,
            ValueError
        ):

            connection.close()

            return render_template(
                "reflection.html",
                entries=[],
                message=(
                    "Please select an emotion intensity."
                ),
                feedback_required=False
            )


        # =================================================
        # VALIDATE EMOTION DIRECTION
        # =================================================

        if emotion_direction not in [
            "negative",
            "positive"
        ]:

            connection.close()

            return render_template(
                "reflection.html",
                entries=[],
                message=(
                    "Please select whether the emotion "
                    "is negative or positive."
                ),
                feedback_required=False
            )


        # =================================================
        # VALIDATE INTENSITY RANGE
        # =================================================

        if emotion_direction == "negative":

            if (
                intensity < -5
                or intensity > -1
            ):

                connection.close()

                return render_template(
                    "reflection.html",
                    entries=[],
                    message=(
                        "A negative emotion must have "
                        "an intensity between -5 and -1."
                    ),
                    feedback_required=False
                )


        else:

            if (
                intensity < 1
                or intensity > 5
            ):

                connection.close()

                return render_template(
                    "reflection.html",
                    entries=[],
                    message=(
                        "A positive emotion must have "
                        "an intensity between +1 and +5."
                    ),
                    feedback_required=False
                )


        # =================================================
        # COMBINE EVIDENCE
        # =================================================

        evidence = (
            "Supports: "
            + supporting_evidence
            + "\n\n"
            + "Challenges: "
            + challenging_evidence
        )


        # =================================================
        # BUILD REFLECTION DATA
        # =================================================

        reflection_data = {

            "situation":
                situation,

            "emotion":
                emotion,

            "intensity":
                intensity,

            "thought":
                thought,

            "evidence":
                evidence,

            "alternative":
                alternative,

            "response":
                response,

            "insights":
                insights
        }


        # =================================================
        # GENERATE ANALYSIS ONCE
        # =================================================

        analysis = get_reflection_analysis(
            reflection_data
        )


        # =================================================
        # SAVE REFLECTION + ANALYSIS
        # =================================================

        connection.execute(
            """
            INSERT INTO reflections (
                user_id,
                situation,
                emotion,
                intensity,
                thought,
                evidence,
                alternative,
                response,
                insights,
                analysis
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
            """,
            (
                session["user_id"],
                situation,
                emotion,
                intensity,
                thought,
                evidence,
                alternative,
                response,
                insights,
                analysis
            )
        )


        connection.commit()

        connection.close()


        # =================================================
        # SEND USER TO FEEDBACK
        # =================================================

        return redirect(
            "/feedback"
        )


    # =====================================================
    # LOAD EXISTING ENTRIES
    # =====================================================

    entries = connection.execute(
        """
        SELECT
            id,
            created_at,
            situation,
            emotion,
            intensity,
            thought,
            evidence,
            alternative,
            response,
            insights
        FROM reflections
        WHERE user_id = %s
        ORDER BY id DESC
        """,
        (session["user_id"],)
    ).fetchall()


    connection.close()


    return render_template(
        "reflection.html",
        entries=entries,
        message=None,
        feedback_required=False
    )
# =========================================================
# DASHBOARD
# =========================================================

# =========================================================
# DASHBOARD
# =========================================================

from datetime import datetime
from zoneinfo import ZoneInfo


@app.route("/dashboard")
def dashboard():

    if "user_id" not in session:
        return redirect("/login")

    connection = get_db()

    # -----------------------------------------------------
    # ILLINOIS TIMEZONE
    # -----------------------------------------------------

    illinois_timezone = ZoneInfo("America/Chicago")

    # -----------------------------------------------------
    # TOTAL REFLECTIONS
    # -----------------------------------------------------

    reflection_count = connection.execute(
        """
        SELECT COUNT(*)
        FROM reflections
        WHERE user_id = %s
        """,
        (session["user_id"],)
    ).fetchone()[0]

    # -----------------------------------------------------
    # RECENT REFLECTIONS
    # -----------------------------------------------------

    recent_reflections = connection.execute(
        """
        SELECT
            id,
            created_at,
            situation,
            emotion,
            intensity,
            thought,
            alternative,
            response,
            insights
        FROM reflections
        WHERE user_id = %s
        ORDER BY id DESC
        LIMIT 5
        """,
        (session["user_id"],)
    ).fetchall()

    # -----------------------------------------------------
    # CONVERT REFLECTION TIMES TO ILLINOIS TIME
    # -----------------------------------------------------

    converted_reflections = []

    for reflection in recent_reflections:

        reflection_data = dict(reflection)

        if reflection_data["created_at"]:

            try:

                utc_time = datetime.strptime(
                    reflection_data["created_at"],
                    "%Y-%m-%d %H:%M:%S"
                ).replace(
                    tzinfo=ZoneInfo("UTC")
                )

                illinois_time = utc_time.astimezone(
                    illinois_timezone
                )

                reflection_data["created_at"] = (
                    illinois_time.strftime(
                        "%B %d, %Y at %I:%M %p"
                    )
                )

            except (ValueError, TypeError):

                pass

        converted_reflections.append(
            reflection_data
        )

    # -----------------------------------------------------
    # MOST COMMON EMOTION
    # -----------------------------------------------------

    emotion_result = connection.execute(
        """
        SELECT
            emotion,
            COUNT(*) AS amount
        FROM reflections
        WHERE user_id = %s
        GROUP BY emotion
        ORDER BY amount DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    if emotion_result:

        common_emotion = emotion_result["emotion"]

    else:

        common_emotion = "Not enough data"

    # -----------------------------------------------------
    # LATEST REFLECTION
    # -----------------------------------------------------

    latest_reflection = connection.execute(
        """
        SELECT
            created_at,
            situation,
            emotion,
            insights
        FROM reflections
        WHERE user_id = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    # -----------------------------------------------------
    # CONVERT LATEST REFLECTION TIME
    # -----------------------------------------------------

    if latest_reflection:

        latest_reflection = dict(
            latest_reflection
        )

        if latest_reflection["created_at"]:

            try:

                utc_time = datetime.strptime(
                    latest_reflection["created_at"],
                    "%Y-%m-%d %H:%M:%S"
                ).replace(
                    tzinfo=ZoneInfo("UTC")
                )

                illinois_time = utc_time.astimezone(
                    illinois_timezone
                )

                latest_reflection["created_at"] = (
                    illinois_time.strftime(
                        "%B %d, %Y at %I:%M %p"
                    )
                )

            except (ValueError, TypeError):

                pass

    # -----------------------------------------------------
    # CLOSE DATABASE
    # -----------------------------------------------------

    connection.close()

    # -----------------------------------------------------
    # SEND DATA TO DASHBOARD
    # -----------------------------------------------------

    return render_template(
        "dashboard.html",
        reflection_count=reflection_count,
        recent_reflections=converted_reflections,
        common_emotion=common_emotion,
        latest_reflection=latest_reflection
    )


# =========================================================
# SIGNUP
# =========================================================

# =========================================================
# SIGNUP
# =========================================================

@app.route("/signup", methods=["GET", "POST"])
def signup():

    if request.method == "POST":

        username = request.form.get("username")
        password = hashlib.sha256(
            request.form.get("password").encode()
        ).hexdigest()

        connection = get_db()

        try:

            connection.execute(
                """
                INSERT INTO users
                (username, email, password)
                VALUES (%s, %s, %s)
                """,
                (
                    username,
                    username + "@rationalmind.local",
                    password
                )
            )

            connection.commit()

        except psycopg.IntegrityError:

            connection.close()

            return render_template(
                "signup.html",
                error="That username is already taken."
            )

        connection.close()

        return redirect("/login")

    return render_template("signup.html")

# =========================================================
# LOGIN
# =========================================================

# =========================================================
# LOGIN
# =========================================================

# =========================================================
# LOGIN
# =========================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form.get("username", "").strip()

        password_input = request.form.get("password", "")

        password = hashlib.sha256(
            password_input.encode()
        ).hexdigest()

        connection = get_db()

        user = connection.execute(
            """
            SELECT id, username
            FROM users
            WHERE username = %s
            AND password = %s
            """,
            (
                username,
                password
            )
        ).fetchone()

        connection.close()

        if user:

            session["user_id"] = user[0]
            session["username"] = user[1]

            return redirect("/dashboard")

        return render_template(
            "login.html",
            error="Incorrect username or password."
        )

    return render_template("login.html")
# =========================================================
# LOGOUT
# =========================================================

@app.route("/logout")
def logout():

    session.clear()

    return redirect("/")


# =========================================================
# WELCOME
# =========================================================

@app.route("/welcome")
def welcome():

    return render_template(
        "welcome.html"
    )


# =========================================================
# FRAMEWORK
# =========================================================

@app.route("/framework")
def framework():

    return render_template(
        "framework.html"
    )


# =========================================================
# HISTORY
# =========================================================

# =========================================================
# HISTORY
# =========================================================
# =====================================================
# HISTORY
# =====================================================

# =========================================================
# HISTORY
# =========================================================

# =========================================================
# HISTORY
# =========================================================

# =========================================================
# HISTORY
# =========================================================

@app.route("/history")
def history():

    if "user_id" not in session:
        return redirect("/login")


    connection = get_db()


    illinois_timezone = ZoneInfo(
        "America/Chicago"
    )


    # =====================================================
    # REFLECTIONS
    # =====================================================

    reflections = connection.execute(
        """
        SELECT
            id,
            created_at,
            situation,
            emotion,
            intensity,
            thought,
            evidence,
            alternative,
            response,
            insights,
            analysis
        FROM reflections
        WHERE user_id = %s
        ORDER BY id DESC
        """,
        (session["user_id"],)
    ).fetchall()


    converted_reflections = []


    # =====================================================
    # PROCESS REFLECTIONS
    # =====================================================

    for reflection in reflections:

        reflection_data = dict(
            reflection
        )


        # -------------------------------------------------
        # TIME
        # -------------------------------------------------

        if reflection_data.get(
            "created_at"
        ):

            try:

                created_at = (
                    reflection_data[
                        "created_at"
                    ]
                )


                if isinstance(
                    created_at,
                    datetime
                ):

                    if created_at.tzinfo is None:

                        created_at = (
                            created_at.replace(
                                tzinfo=ZoneInfo("UTC")
                            )
                        )

                else:

                    created_at = (
                        datetime.strptime(
                            str(created_at),
                            "%Y-%m-%d %H:%M:%S"
                        ).replace(
                            tzinfo=ZoneInfo("UTC")
                        )
                    )


                reflection_data["created_at"] = (
                    created_at
                    .astimezone(
                        illinois_timezone
                    )
                    .strftime(
                        "%B %d, %Y at %I:%M %p"
                    )
                )


            except (
                ValueError,
                TypeError
            ):

                pass


        # -------------------------------------------------
        # OLD REFLECTION FALLBACK
        # -------------------------------------------------

        if not reflection_data.get(
            "analysis"
        ):

            try:

                fallback = analyze_reflection(
                    reflection_data
                )


                reflection_data["analysis"] = (
                    "\n\n".join(
                        select_reflection_analysis(
                            fallback
                        )
                    )
                )


            except Exception as error:

                print(
                    "Reflection fallback error:",
                    error
                )


                reflection_data["analysis"] = ""


        # -------------------------------------------------
        # CREATE LOCAL SUMMARY
        # -------------------------------------------------

        reflection_data[
            "analysis_summary"
        ] = make_analysis_summary(
            reflection_data.get(
                "analysis",
                ""
            )
        )


        converted_reflections.append(
            reflection_data
        )


    # =====================================================
    # DECISIONS
    # =====================================================

    decisions = connection.execute(
        """
        SELECT
            id,
            created_at,
            situation,
            goal,
            option_a,
            option_b,
            decision_choice,
            reasoning,
            analysis
        FROM decisions
        WHERE user_id = %s
        ORDER BY id DESC
        """,
        (session["user_id"],)
    ).fetchall()


    converted_decisions = []


    # =====================================================
    # PROCESS DECISIONS
    # =====================================================

    for decision in decisions:

        decision_data = dict(
            decision
        )


        # -------------------------------------------------
        # TIME
        # -------------------------------------------------

        if decision_data.get(
            "created_at"
        ):

            try:

                created_at = (
                    decision_data[
                        "created_at"
                    ]
                )


                if isinstance(
                    created_at,
                    datetime
                ):

                    if created_at.tzinfo is None:

                        created_at = (
                            created_at.replace(
                                tzinfo=ZoneInfo("UTC")
                            )
                        )

                else:

                    created_at = (
                        datetime.strptime(
                            str(created_at),
                            "%Y-%m-%d %H:%M:%S"
                        ).replace(
                            tzinfo=ZoneInfo("UTC")
                        )
                    )


                decision_data["created_at"] = (
                    created_at
                    .astimezone(
                        illinois_timezone
                    )
                    .strftime(
                        "%B %d, %Y at %I:%M %p"
                    )
                )


            except (
                ValueError,
                TypeError
            ):

                pass


        # -------------------------------------------------
        # GET PRIORITIES
        # -------------------------------------------------

        stored_goal = (
            decision_data.get(
                "goal"
            ) or ""
        ).strip()


        if stored_goal.lower().startswith(
            "priorities:"
        ):

            decision_data["priorities"] = (
                stored_goal[
                    len("Priorities:"):
                ].strip()
            )

        else:

            decision_data["priorities"] = (
                stored_goal
            )


        # -------------------------------------------------
        # OLD DECISION FALLBACK
        # -------------------------------------------------

        if not decision_data.get(
            "analysis"
        ):

            try:

                # These fields are only needed
                # by the legacy fallback analyzer.

                decision_data["facts"] = ""

                decision_data["assumptions"] = ""

                decision_data["benefits_a"] = ""

                decision_data["drawbacks_a"] = ""

                decision_data["benefits_b"] = ""

                decision_data["drawbacks_b"] = ""

                decision_data["short_term"] = ""

                decision_data["long_term"] = ""


                fallback = analyze_decision(
                    decision_data
                )


                decision_data["analysis"] = (
                    "\n\n".join(
                        select_decision_analysis(
                            fallback
                        )
                    )
                )


            except Exception as error:

                print(
                    "Decision fallback error:",
                    error
                )


                decision_data["analysis"] = ""


        # -------------------------------------------------
        # CREATE LOCAL SUMMARY
        # -------------------------------------------------

        decision_data[
            "analysis_summary"
        ] = make_analysis_summary(
            decision_data.get(
                "analysis",
                ""
            )
        )


        converted_decisions.append(
            decision_data
        )


    # =====================================================
    # CLOSE
    # =====================================================

    connection.close()


    # =====================================================
    # RENDER HISTORY
    # =====================================================

    return render_template(
        "history.html",
        reflections=converted_reflections,
        decisions=converted_decisions
    )

# =========================================================
# FEEDBACK
# =========================================================

# =========================================================
# FEEDBACK
# =========================================================

@app.route("/feedback", methods=["GET", "POST"])
def feedback():

    if "user_id" not in session:
        return redirect("/login")

    connection = get_db()

    # -----------------------------------------------------
    # FIND MOST RECENT REFLECTION
    # -----------------------------------------------------

    latest_reflection = connection.execute(
        """
        SELECT
            id,
            emotion,
            intensity
        FROM reflections
        WHERE user_id = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (session["user_id"],)
    ).fetchone()

    # -----------------------------------------------------
    # CHECK WHETHER REFLECTION ALREADY HAS FEEDBACK
    # -----------------------------------------------------

    has_feedback = False

    if latest_reflection:

        existing_feedback = connection.execute(
            """
            SELECT id
            FROM feedback
            WHERE reflection_id = %s
            LIMIT 1
            """,
            (latest_reflection["id"],)
        ).fetchone()

        if existing_feedback:

            has_feedback = True

    # =====================================================
    # POST
    # =====================================================

    if request.method == "POST":

        # -------------------------------------------------
        # NO REFLECTION
        # -------------------------------------------------

        if not latest_reflection:

            connection.close()

            return render_template(
                "feedback.html",
                can_submit=False,
                error=(
                    "Please complete a reflection "
                    "before submitting feedback."
                )
            )

        # -------------------------------------------------
        # FEEDBACK ALREADY SUBMITTED
        # -------------------------------------------------

        if has_feedback:

            connection.close()

            return render_template(
                "feedback.html",
                can_submit=False,
                error=(
                    "You have already submitted feedback "
                    "for your most recent reflection. "
                    "Complete another reflection before "
                    "submitting new feedback."
                )
            )

        # -------------------------------------------------
        # GET FORM DATA
        # -------------------------------------------------

        rating = request.form.get(
            "rating"
        )

        comment = request.form.get(
            "comment",
            ""
        ).strip()

        after_emotion = request.form.get(
            "after_emotion"
        )

        after_intensity = request.form.get(
            "after_intensity"
        )

        # -------------------------------------------------
        # OTHER EMOTION
        # -------------------------------------------------

        if after_emotion == "Other":

            after_emotion = request.form.get(
                "other_emotion",
                ""
            ).strip()

        # -------------------------------------------------
        # VALIDATION
        # -------------------------------------------------

        if not rating:

            connection.close()

            return render_template(
                "feedback.html",
                can_submit=True,
                error="Please select a rating."
            )

        if not after_emotion:

            connection.close()

            return render_template(
                "feedback.html",
                can_submit=True,
                error=(
                    "Please select or enter your emotion."
                )
            )

        if not after_intensity:

            connection.close()

            return render_template(
                "feedback.html",
                can_submit=True,
                error=(
                    "Please select your emotional intensity."
                )
            )

        # -------------------------------------------------
        # SAVE FEEDBACK
        # -------------------------------------------------

        connection.execute(
            """
            INSERT INTO feedback (
                user_id,
                reflection_id,
                rating,
                comment,
                after_emotion,
                after_intensity
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                session["user_id"],
                latest_reflection["id"],
                rating,
                comment,
                after_emotion,
                after_intensity
            )
        )

        connection.commit()

        connection.close()

        return render_template(
            "feedback.html",
            submitted=True,
            can_submit=False
        )

    # =====================================================
    # GET
    # =====================================================

    connection.close()

    # -----------------------------------------------------
    # NO REFLECTION YET
    # -----------------------------------------------------

    if not latest_reflection:

        return render_template(
            "feedback.html",
            can_submit=False
        )

    # -----------------------------------------------------
    # REFLECTION ALREADY HAS FEEDBACK
    # -----------------------------------------------------

    if has_feedback:

        return render_template(
            "feedback.html",
            can_submit=False,
            already_submitted=True
        )

    # -----------------------------------------------------
    # REFLECTION EXISTS AND NEEDS FEEDBACK
    # -----------------------------------------------------

    return render_template(
        "feedback.html",
        can_submit=True
    )
# =========================================================
# FEEDBACK RESULTS
# =========================================================

# =========================================================
# FEEDBACK RESULTS
# =========================================================

@app.route("/feedback-results")
def feedback_results():

    if "user_id" not in session:
        return redirect("/login")

    connection = get_db()

    # -----------------------------------------------------
    # ILLINOIS TIMEZONE
    # -----------------------------------------------------

    illinois_timezone = ZoneInfo("America/Chicago")

    # -----------------------------------------------------
    # CREATOR-ONLY ACCESS
    # -----------------------------------------------------

    user = connection.execute(
        """
        SELECT username
        FROM users
        WHERE id = %s
        """,
        (session["user_id"],)
    ).fetchone()

    if (
        not user
        or user["username"].strip().lower()
        != CREATOR_USERNAME.strip().lower()
    ):

        connection.close()

        return redirect("/dashboard")

    # -----------------------------------------------------
    # ALL FEEDBACK
    # -----------------------------------------------------

    feedback_rows = connection.execute(
        """
        SELECT *
        FROM feedback
        ORDER BY id DESC
        """
    ).fetchall()

    # -----------------------------------------------------
    # CONVERT FEEDBACK TIMES
    # -----------------------------------------------------

    feedback = []

    for item in feedback_rows:

        feedback_data = dict(item)

        if feedback_data["created_at"]:

            try:

                utc_time = datetime.strptime(
                    feedback_data["created_at"],
                    "%Y-%m-%d %H:%M:%S"
                ).replace(
                    tzinfo=ZoneInfo("UTC")
                )

                illinois_time = utc_time.astimezone(
                    illinois_timezone
                )

                feedback_data["created_at"] = (
                    illinois_time.strftime(
                        "%B %d, %Y at %I:%M %p"
                    )
                )

            except (ValueError, TypeError):

                pass

        feedback.append(
            feedback_data
        )

    # -----------------------------------------------------
    # AVERAGE RATING
    # -----------------------------------------------------

    average = connection.execute(
        """
        SELECT AVG(rating)
        FROM feedback
        """
    ).fetchone()[0]

    if average is not None:

        average = round(
            average,
            1
        )

    # -----------------------------------------------------
    # BEFORE / AFTER
    # -----------------------------------------------------

    comparison_data = connection.execute(
        """
        SELECT
            f.id,
            f.after_emotion,
            f.after_intensity,
            r.emotion AS before_emotion,
            r.intensity AS before_intensity
        FROM feedback f
        LEFT JOIN reflections r
            ON r.id = f.reflection_id
        WHERE
            f.after_intensity IS NOT NULL
        """
    ).fetchall()

    # -----------------------------------------------------
    # BUILD COMPARISONS
    # -----------------------------------------------------

    comparisons = []

    for item in comparison_data:

        try:

            before_intensity = int(
                item["before_intensity"]
            )

            after_intensity = int(
                item["after_intensity"]
            )

        except (TypeError, ValueError):

            continue

        before_emotion = (
            item["before_emotion"]
            or ""
        ).strip().lower()

        after_emotion = (
            item["after_emotion"]
            or ""
        ).strip().lower()

        # -------------------------------------------------
        # CALCULATE CHANGE
        # -------------------------------------------------

        if before_intensity < 0:

            change = (
                abs(before_intensity)
                - abs(after_intensity)
            )

        else:

            change = (
                after_intensity
                - before_intensity
            )

        comparisons.append({

            "before_emotion":
                item["before_emotion"],

            "before_intensity":
                before_intensity,

            "after_emotion":
                item["after_emotion"],

            "after_intensity":
                after_intensity,

            "change":
                change

        })

    # -----------------------------------------------------
    # SUMMARY STATISTICS
    # -----------------------------------------------------

    if comparisons:

        average_before = round(
            sum(
                abs(
                    item["before_intensity"]
                )
                for item in comparisons
            )
            / len(comparisons),
            1
        )

        average_after = round(
            sum(
                abs(
                    item["after_intensity"]
                )
                for item in comparisons
            )
            / len(comparisons),
            1
        )

        average_change = round(
            average_before
            - average_after,
            1
        )

        improved_count = sum(
            1
            for item in comparisons
            if item["change"] > 0
        )

        improvement_percentage = round(
            (
                improved_count
                / len(comparisons)
            ) * 100
        )

    else:

        average_before = None
        average_after = None
        average_change = None
        improvement_percentage = None

    # -----------------------------------------------------
    # CLOSE DATABASE
    # -----------------------------------------------------

    connection.close()

    # -----------------------------------------------------
    # SEND DATA TO TEMPLATE
    # -----------------------------------------------------

    return render_template(
        "feedback_results.html",

        feedback=feedback,

        average=average,

        comparisons=comparisons,

        average_before=average_before,

        average_after=average_after,

        average_change=average_change,

        improvement_percentage=(
            improvement_percentage
        )
    )

# =========================================================
# CREATOR DASHBOARD
# =========================================================

@app.route("/creator")
def creator():

    if "user_id" not in session:
        return redirect("/login")

    connection = get_db()

    try:

        # =====================================================
        # CREATOR-ONLY ACCESS
        # =====================================================

        user = connection.execute(
            """
            SELECT username
            FROM users
            WHERE id = %s
            """,
            (session["user_id"],)
        ).fetchone()

        if not user:
            return redirect("/dashboard")

        if user["username"].strip().lower() != CREATOR_USERNAME:
            return redirect("/dashboard")


        # =====================================================
        # OVERVIEW
        # =====================================================

        total_users = connection.execute(
            """
            SELECT COUNT(*)
            FROM users
            """
        ).fetchone()[0]

        total_reflections = connection.execute(
            """
            SELECT COUNT(*)
            FROM reflections
            """
        ).fetchone()[0]

        total_feedback = connection.execute(
            """
            SELECT COUNT(*)
            FROM feedback
            """
        ).fetchone()[0]

        average_rating = connection.execute(
            """
            SELECT AVG(rating)
            FROM feedback
            """
        ).fetchone()[0]

        if average_rating is not None:
            average_rating = round(float(average_rating), 1)


        # =====================================================
        # FEEDBACK COVERAGE
        # =====================================================
        # Counts reflections that actually have feedback.
        # This prevents the percentage from becoming misleading
        # if old/duplicate data exists.

        feedback_reflections = connection.execute(
            """
            SELECT COUNT(DISTINCT reflection_id)
            FROM feedback
            WHERE reflection_id IS NOT NULL
            """
        ).fetchone()[0]

        feedback_rate = None

        if total_reflections > 0:

            feedback_rate = round(
                (
                    feedback_reflections
                    / total_reflections
                ) * 100
            )


        # =====================================================
        # VALID BEFORE / AFTER COMPARISONS
        # =====================================================

        comparison_rows = connection.execute(
            """
            SELECT
                f.id,
                r.emotion AS before_emotion,
                r.intensity AS before_intensity,
                f.after_emotion,
                f.after_intensity,
                f.rating,
                f.comment,
                f.created_at
            FROM feedback f
            JOIN reflections r
                ON r.id = f.reflection_id
            WHERE
                r.intensity IS NOT NULL
                AND f.after_intensity IS NOT NULL
            ORDER BY f.id DESC
            """
        ).fetchall()


        # =====================================================
        # OUTCOME COUNTS
        # =====================================================

        improved = 0
        unchanged = 0
        worsened = 0

        negative_before_values = []
        negative_after_values = []

        positive_before_values = []
        positive_after_values = []

        comparisons = []


        for row in comparison_rows:

            try:

                before = int(
                    row["before_intensity"]
                )

                after = int(
                    row["after_intensity"]
                )

            except (TypeError, ValueError):

                continue


            # -------------------------------------------------
            # NEGATIVE EMOTION
            # -------------------------------------------------

            if before < 0:

                negative_before_values.append(
                    abs(before)
                )

                negative_after_values.append(
                    abs(after)
                )

                change = (
                    abs(before)
                    - abs(after)
                )


            # -------------------------------------------------
            # POSITIVE EMOTION
            # -------------------------------------------------

            elif before > 0:

                positive_before_values.append(
                    before
                )

                positive_after_values.append(
                    after
                )

                change = (
                    after
                    - before
                )

            else:

                continue


            # -------------------------------------------------
            # CLASSIFY OUTCOME
            # -------------------------------------------------

            if change > 0:

                outcome = "Improved"
                improved += 1

            elif change == 0:

                outcome = "No change"
                unchanged += 1

            else:

                outcome = "Worsened"
                worsened += 1


            comparisons.append({

                "before_emotion":
                    row["before_emotion"],

                "after_emotion":
                    row["after_emotion"],

                "before":
                    before,

                "after":
                    after,

                "change":
                    change,

                "outcome":
                    outcome

            })


        # =====================================================
        # COMPARISON TOTAL
        # =====================================================

        total_comparisons = len(
            comparisons
        )


        # =====================================================
        # IMPROVEMENT RATE
        # =====================================================

        improvement_percentage = None

        if total_comparisons > 0:

            improvement_percentage = round(
                (
                    improved
                    / total_comparisons
                ) * 100
            )


        # =====================================================
        # NEGATIVE EMOTIONAL INTENSITY
        # =====================================================

        average_negative_before = None
        average_negative_after = None
        negative_change = None

        if negative_before_values:

            average_negative_before = round(
                sum(
                    negative_before_values
                )
                / len(
                    negative_before_values
                ),
                1
            )

            average_negative_after = round(
                sum(
                    negative_after_values
                )
                / len(
                    negative_after_values
                ),
                1
            )

            negative_change = round(
                average_negative_before
                - average_negative_after,
                1
            )


        # =====================================================
        # POSITIVE EMOTIONAL INTENSITY
        # =====================================================

        average_positive_before = None
        average_positive_after = None
        positive_change = None

        if positive_before_values:

            average_positive_before = round(
                sum(
                    positive_before_values
                )
                / len(
                    positive_before_values
                ),
                1
            )

            average_positive_after = round(
                sum(
                    positive_after_values
                )
                / len(
                    positive_after_values
                ),
                1
            )

            positive_change = round(
                average_positive_after
                - average_positive_before,
                1
            )


        # =====================================================
        # EMOTION TRANSITIONS
        # =====================================================

        transition_rows = connection.execute(
            """
            SELECT
                TRIM(r.emotion) AS before_emotion,
                TRIM(f.after_emotion) AS after_emotion,
                COUNT(*) AS amount
            FROM feedback f
            JOIN reflections r
                ON r.id = f.reflection_id
            WHERE
                r.emotion IS NOT NULL
                AND f.after_emotion IS NOT NULL
                AND TRIM(r.emotion) != ''
                AND TRIM(f.after_emotion) != ''
            GROUP BY
                TRIM(r.emotion),
                TRIM(f.after_emotion)
            ORDER BY
                amount DESC
            LIMIT 10
            """
        ).fetchall()

        transitions = []

        for row in transition_rows:

            transitions.append({

                "before":
                    row["before_emotion"],

                "after":
                    row["after_emotion"],

                "amount":
                    row["amount"]

            })


        # =====================================================
        # MOST COMMON STARTING EMOTION
        # =====================================================

        starting_emotion = connection.execute(
            """
            SELECT
                TRIM(emotion) AS emotion,
                COUNT(*) AS amount
            FROM reflections
            WHERE
                emotion IS NOT NULL
                AND TRIM(emotion) != ''
            GROUP BY TRIM(emotion)
            ORDER BY amount DESC
            LIMIT 1
            """
        ).fetchone()


        # =====================================================
        # MOST COMMON ENDING EMOTION
        # =====================================================

        ending_emotion = connection.execute(
            """
            SELECT
                TRIM(after_emotion) AS emotion,
                COUNT(*) AS amount
            FROM feedback
            WHERE
                after_emotion IS NOT NULL
                AND TRIM(after_emotion) != ''
            GROUP BY TRIM(after_emotion)
            ORDER BY amount DESC
            LIMIT 1
            """
        ).fetchone()


        # =====================================================
        # TOP STARTING EMOTIONS
        # =====================================================

        starting_emotions = connection.execute(
            """
            SELECT
                TRIM(emotion) AS emotion,
                COUNT(*) AS amount
            FROM reflections
            WHERE
                emotion IS NOT NULL
                AND TRIM(emotion) != ''
            GROUP BY TRIM(emotion)
            ORDER BY amount DESC
            LIMIT 5
            """
        ).fetchall()


        # =====================================================
        # TOP ENDING EMOTIONS
        # =====================================================

        ending_emotions = connection.execute(
            """
            SELECT
                TRIM(after_emotion) AS emotion,
                COUNT(*) AS amount
            FROM feedback
            WHERE
                after_emotion IS NOT NULL
                AND TRIM(after_emotion) != ''
            GROUP BY TRIM(after_emotion)
            ORDER BY amount DESC
            LIMIT 5
            """
        ).fetchall()


        # =====================================================
        # RECENT FEEDBACK
        # =====================================================

        recent_feedback_rows = connection.execute(
            """
            SELECT
                f.rating,
                f.comment,
                f.after_emotion,
                f.after_intensity,
                f.created_at,
                r.emotion AS before_emotion,
                r.intensity AS before_intensity
            FROM feedback f
            LEFT JOIN reflections r
                ON r.id = f.reflection_id
            ORDER BY f.id DESC
            LIMIT 10
            """
        ).fetchall()


        # =====================================================
        # FORMAT TIMESTAMPS
        # =====================================================

        recent_feedback = []

        for item in recent_feedback_rows:

            feedback_data = dict(item)

            timestamp = feedback_data.get(
                "created_at"
            )

            if timestamp:

                try:

                    if isinstance(
                        timestamp,
                        datetime
                    ):

                        if timestamp.tzinfo is None:

                            timestamp = timestamp.replace(
                                tzinfo=timezone.utc
                            )

                    else:

                        timestamp = datetime.strptime(
                            str(timestamp),
                            "%Y-%m-%d %H:%M:%S"
                        ).replace(
                            tzinfo=timezone.utc
                        )

                    timestamp = timestamp.astimezone(
                        ZoneInfo("America/Chicago")
                    )

                    feedback_data["created_at"] = (
                        timestamp.strftime(
                            "%B %d, %Y at %I:%M %p"
                        )
                    )

                except (
                    ValueError,
                    TypeError
                ):

                    pass

            recent_feedback.append(
                feedback_data
            )


        # =====================================================
        # GROWTH SIGNAL
        # =====================================================

        if total_comparisons < 5:

            growth_signal = (
                "The dataset is still developing. "
                "Continue collecting reflections and feedback "
                "before drawing strong conclusions."
            )

            growth_level = "Early data"

        elif improvement_percentage >= 70:

            growth_signal = (
                "Most reported comparisons currently move "
                "in the intended direction. This is an "
                "encouraging descriptive pattern, although "
                "the data does not establish causation."
            )

            growth_level = "Encouraging"

        elif improvement_percentage >= 50:

            growth_signal = (
                "More reported comparisons currently improve "
                "than worsen. Continued data collection will "
                "help determine whether this pattern remains "
                "consistent."
            )

            growth_level = "Mixed but positive"

        else:

            growth_signal = (
                "Reported outcomes are currently mixed. "
                "More data is needed to determine whether "
                "a stable pattern exists."
            )

            growth_level = "Mixed"


        # =====================================================
        # RETURN DASHBOARD
        # =====================================================

        return render_template(

            "creator.html",

            # Overview
            total_users=total_users,
            total_reflections=total_reflections,
            total_feedback=total_feedback,
            average_rating=average_rating,

            # Coverage
            feedback_reflections=
                feedback_reflections,

            feedback_rate=
                feedback_rate,

            total_comparisons=
                total_comparisons,

            # Impact
            average_negative_before=
                average_negative_before,

            average_negative_after=
                average_negative_after,

            negative_change=
                negative_change,

            average_positive_before=
                average_positive_before,

            average_positive_after=
                average_positive_after,

            positive_change=
                positive_change,

            # Outcomes
            improved=improved,
            unchanged=unchanged,
            worsened=worsened,

            improvement_percentage=
                improvement_percentage,

            # Patterns
            transitions=transitions,

            starting_emotion=
                starting_emotion,

            ending_emotion=
                ending_emotion,

            starting_emotions=
                starting_emotions,

            ending_emotions=
                ending_emotions,

            # Feedback
            recent_feedback=
                recent_feedback,

            # Growth
            growth_signal=
                growth_signal,

            growth_level=
                growth_level

        )

    finally:

        connection.close()


# =========================================================
# INITIALIZE DATABASE
# =========================================================

init_db()


# =========================================================
# RUN APPLICATION
# =========================================================

if __name__ == "__main__":

    init_db()

    app.run(debug=True)
