"""Synthetic MusicXML fixtures for automated and end-to-end testing (explicitly labeled synthetic)."""

from __future__ import annotations

from pathlib import Path


def build_violin_etude_xml(title: str = "Synthetic Violin Etude 3/4", measures: int = 8) -> str:
    """Create a clean 3/4, 1-flat (F major) single-voice violin MusicXML."""
    m_blocks = []
    # Pattern: C5, Bb4, A4, Bb4, C5, D5 (six eighth notes = 3 quarters)
    pattern = [
        ("C", 0, 5),
        ("B", -1, 4),
        ("A", 0, 4),
        ("B", -1, 4),
        ("C", 0, 5),
        ("D", 0, 5),
    ]
    for m in range(1, measures + 1):
        attrs = ""
        if m == 1:
            attrs = """
      <attributes>
        <divisions>2</divisions>
        <key><fifths>-1</fifths></key>
        <time><beats>3</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>"""
        notes = []
        if m < measures:
            for step, alt, octv in pattern:
                alt_xml = f"<alter>{alt}</alter>" if alt != 0 else ""
                notes.append(
                    f"""      <note>
        <pitch><step>{step}</step>{alt_xml}<octave>{octv}</octave></pitch>
        <duration>1</duration><voice>1</voice><type>eighth</type>
      </note>"""
                )
        else:
            notes.append(
                """      <note>
        <pitch><step>F</step><octave>4</octave></pitch>
        <duration>2</duration><voice>1</voice><type>quarter</type>
      </note>
      <note><rest/><duration>2</duration><voice>1</voice><type>quarter</type></note>
      <note><rest/><duration>2</duration><voice>1</voice><type>quarter</type></note>
      <barline location="right"><bar-style>light-heavy</bar-style></barline>"""
            )
        m_blocks.append(f'    <measure number="{m}">{attrs}\n' + "\n".join(notes) + "\n    </measure>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<score-partwise version="4.0">\n'
        f"  <work><work-title>{title}</work-title></work>\n"
        '  <part-list><score-part id="P1"><part-name>Violin</part-name></score-part></part-list>\n'
        '  <part id="P1">\n' + "\n".join(m_blocks) + "\n  </part>\n</score-partwise>\n"
    )


def build_piano_grand_staff_xml() -> str:
    """Create a 4/4 piano grand-staff (2 staves, 2 voices, chord) MusicXML."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Synthetic Piano Grand Staff</work-title></work>
  <part-list>
    <score-part id="P1"><part-name>Piano</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>2</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <staves>2</staves>
        <clef number="1"><sign>G</sign><line>2</line></clef>
        <clef number="2"><sign>F</sign><line>4</line></clef>
      </attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <note><chord/><pitch><step>E</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <note><pitch><step>G</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <backup><duration>8</duration></backup>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>8</duration><voice>5</voice><type>whole</type><staff>2</staff></note>
    </measure>
    <measure number="2">
      <note><pitch><step>F</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><staff>1</staff></note>
      <backup><duration>8</duration></backup>
      <note><pitch><step>G</step><octave>2</octave></pitch><duration>8</duration><voice>5</voice><type>whole</type><staff>2</staff></note>
      <barline location="right"><bar-style>light-heavy</bar-style></barline>
    </measure>
  </part>
</score-partwise>
"""


def build_pickup_and_tuplet_xml() -> str:
    """Create a 4/4 score with anacrusis (pickup), dotted notes, and eighth-note triplet."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Synthetic Pickup and Tuplet</work-title></work>
  <part-list><score-part id="P1"><part-name>Flute</part-name></score-part></part-list>
  <part id="P1">
    <measure number="0" implicit="yes">
      <attributes>
        <divisions>6</divisions>
        <key><fifths>1</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>6</duration><voice>1</voice><type>quarter</type></note>
    </measure>
    <measure number="1">
      <note><pitch><step>A</step><octave>4</octave></pitch><duration>9</duration><voice>1</voice><type>quarter</type><dot/></note>
      <note><pitch><step>B</step><octave>4</octave></pitch><duration>3</duration><voice>1</voice><type>eighth</type></note>
      <note>
        <pitch><step>C</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>eighth</type>
        <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
      </note>
      <note>
        <pitch><step>D</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>eighth</type>
        <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
      </note>
      <note>
        <pitch><step>E</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>eighth</type>
        <time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
      </note>
      <note><pitch><step>D</step><octave>5</octave></pitch><duration>6</duration><voice>1</voice><type>quarter</type></note>
    </measure>
    <measure number="2">
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>18</duration><voice>1</voice><type>half</type><dot/></note>
      <barline location="right"><bar-style>light-heavy</bar-style></barline>
    </measure>
  </part>
</score-partwise>
"""


def build_string_quartet_xml() -> str:
    """Create a 4-part string quartet (Violin I, Violin II, Viola, Cello) MusicXML."""
    parts_meta = [
        ("P1", "Violin I", "G", 2, ("G", 4)),
        ("P2", "Violin II", "G", 2, ("D", 4)),
        ("P3", "Viola", "C", 3, ("B", 3)),
        ("P4", "Cello", "F", 4, ("G", 2)),
    ]
    pl = "\n".join(
        f'    <score-part id="{pid}"><part-name>{name}</part-name></score-part>'
        for pid, name, *_ in parts_meta
    )
    parts_xml = []
    for pid, name, sign, line, (step, octv) in parts_meta:
        parts_xml.append(
            f"""  <part id="{pid}">
    <measure number="1">
      <attributes>
        <divisions>1</divisions>
        <key><fifths>1</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>{sign}</sign><line>{line}</line></clef>
      </attributes>
      <note><pitch><step>{step}</step><octave>{octv}</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type></note>
      <barline location="right"><bar-style>light-heavy</bar-style></barline>
    </measure>
  </part>"""
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<score-partwise version="4.0">\n'
        "  <work><work-title>Synthetic String Quartet</work-title></work>\n"
        f"  <part-list>\n{pl}\n  </part-list>\n"
        + "\n".join(parts_xml)
        + "\n</score-partwise>\n"
    )


def build_two_voices_same_staff_xml() -> str:
    """Create a single-staff score with two independent voices (polyphony on one staff)."""
    return """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Synthetic Two Voices Same Staff</work-title></work>
  <part-list><score-part id="P1"><part-name>Guitar</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>2</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>quarter</type><stem>up</stem></note>
      <note><pitch><step>D</step><octave>5</octave></pitch><duration>2</duration><voice>1</voice><type>quarter</type><stem>up</stem></note>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>half</type><stem>up</stem></note>
      <backup><duration>8</duration></backup>
      <note><pitch><step>A</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><type>half</type><stem>down</stem></note>
      <note><pitch><step>E</step><octave>3</octave></pitch><duration>4</duration><voice>2</voice><type>half</type><stem>down</stem></note>
      <barline location="right"><bar-style>light-heavy</bar-style></barline>
    </measure>
  </part>
</score-partwise>
"""


def write_fixture(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path
