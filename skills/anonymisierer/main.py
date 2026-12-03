"""Anonymisierer – Skill-Huelle.

DIESER SKILL BRINGT ABSICHTLICH KEINE WERKZEUGE MIT. Er ist der Ein/Aus-Schalter
und der Ort der Administrator-Einstellungen (Reiter "Anonymisierer"). Die
Arbeit macht ``backend/anonymisierer.py``, eingehaengt in JEDEN Modellaufruf
ueber ``llm.LLMProvider.__init_subclass__`` – ein Werkzeug waere der falsche
Ort: das Modell koennte es auslassen.

System-Skill: vorinstalliert und ab Werk aktiv, aber abschaltbar. Die Wirkung
beginnt erst, wenn ein Benutzer den Chat-Schalter setzt oder der Administrator
eine Vorgabe bzw. Pflicht einstellt – ein frisch aktivierter Skill aendert also
keinen Lauf.
"""


def get_tools():
    """Keine Werkzeuge – siehe Modul-Docstring. Die Funktion muss existieren:
    der SkillManager ruft sie bei jedem Laden."""
    return []
