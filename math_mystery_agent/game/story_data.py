"""Fictional, age-appropriate story world, suspects, analogies, and lore documents.

All characters, groups (such as the K-pop cover crew VELVET NOVA and pop artist
Luna Ray), and venues are 100% original and synthetic so the repository stays
timeless, copyright-safe, and free of any real-world personal data.
"""

from __future__ import annotations

from dataclasses import dataclass

from math_mystery_agent.schemas import AnalogyTheme, MathTopic

CASE_TITLE = "The Case of the Missing Encore Trophy"

OPENING_HOOK = (
    "Welcome to Starlight Academy, right before the sparkling Winter Showcase finale begins! "
    "Ten minutes ago, the Crystal Encore Trophy vanished from the backstage green room table. "
    "Five talented club captains walked past that hallway, and each left a trail of numbers. "
    "Solve five math clues across campus to clear innocent friends and locate the hidden trophy."
)


@dataclass(frozen=True)
class SuspectProfile:
    """Fictional suspect in the Starlight Academy Winter Showcase mystery."""

    suspect_id: str
    name: str
    role: str
    hobby_theme: AnalogyTheme
    signature_item: str
    alibi_detail: str
    wholesome_motive: str


SUSPECTS: tuple[SuspectProfile, ...] = (
    SuspectProfile(
        suspect_id="sora",
        name="Sora Takahashi",
        role="Lead Recital Pianist",
        hobby_theme="piano",
        signature_item="brass metronome and silver treble-clef pin",
        alibi_detail=(
            "was tuning the upright piano and recording a duet warm-up with the music "
            "teacher when the trophy disappeared"
        ),
        wholesome_motive=(
            "borrowed the Crystal Encore Trophy to tuck a handwritten thank-you chord sheet "
            "inside its velvet base, then hid it safely near the rink so nobody would peek "
            "before the surprise finale bow!"
        ),
    ),
    SuspectProfile(
        suspect_id="mina",
        name="Mina Park",
        role="Captain of the VELVET NOVA K-Pop Dance Crew",
        hobby_theme="kpop",
        signature_item="pastel-lavender lightstick and holographic photocard sleeve",
        alibi_detail=(
            "was syncing eight-count chorus formations on the studio camera with six "
            "teammates during the exact missing window"
        ),
        wholesome_motive=(
            "carried the Crystal Encore Trophy off to wrap it in matching lavender and mint "
            "comeback ribbons for a surprise group photo, then hurried to stage call and "
            "left it tucked in a padded locker by the rink!"
        ),
    ),
    SuspectProfile(
        suspect_id="zoe",
        name="Zoe Brooks",
        role="Campus Radio DJ and Pop Playlist Curator",
        hobby_theme="pop_music",
        signature_item="rose-gold wireless headphones and glittery vinyl sticker",
        alibi_detail=(
            "was broadcasting the live pre-show countdown playlist from the locked glass "
            "radio booth in front of twenty listeners"
        ),
        wholesome_motive=(
            "moved the Crystal Encore Trophy to attach a tiny glowing LED clip synced to "
            "the finale pop remix, then stashed it by the rink bench when her headset "
            "buzzed for an emergency sound check!"
        ),
    ),
    SuspectProfile(
        suspect_id="maya",
        name="Maya Rivera",
        role="Swim Team Freestyle Anchor",
        hobby_theme="swimming",
        signature_item="mirrored teal goggles and waterproof yellow stopwatch",
        alibi_detail=(
            "was logging timed freestyle relay splits with Coach Lin on the far side of "
            "the pool deck the entire time"
        ),
        wholesome_motive=(
            "spotted a splash of glitter punch near the trophy table, whisked the Crystal "
            "Encore Trophy away to buff it dry with a clean microfiber towel, and stored "
            "it safely beside the rink so it would shine on stage!"
        ),
    ),
    SuspectProfile(
        suspect_id="chloe",
        name="Chloe Bennett",
        role="Varsity Figure Skater",
        hobby_theme="ice_skating",
        signature_item="silver-blade skate guards and sky-blue satin ribbon",
        alibi_detail=(
            "was practicing double-axel landings under the main rink spotlight while the "
            "ice-crew timer recorded every lap"
        ),
        wholesome_motive=(
            "carried the Crystal Encore Trophy over to the rink to tighten its loose star "
            "topper with her skate-blade mini screwdriver, then tucked it inside the "
            "padded bench cubby right before her warm-up call!"
        ),
    ),
)

SUSPECTS_BY_ID: dict[str, SuspectProfile] = {s.suspect_id: s for s in SUSPECTS}

# Cross-theme analogy tips so any math topic can be explained using the player's favorite hobby.
ANALOGY_TIPS: dict[tuple[MathTopic, AnalogyTheme], str] = {
    ("fractions", "piano"): (
        "Think of a 4/4 piano measure: one half note equals two quarter notes, so finding "
        "a common denominator is just rewriting every beat on the same rhythm grid."
    ),
    ("fractions", "kpop"): (
        "Picture splitting a K-pop comeback song into equal 8-count blocks. You can only "
        "add two dance parts smoothly once both use the exact same beat size."
    ),
    ("fractions", "pop_music"): (
        "Imagine slicing a one-hour tour playlist into equal chunks. Matching denominators "
        "is like putting every track length in the same unit before totaling the queue."
    ),
    ("fractions", "swimming"): (
        "Picture a 100-meter pool race divided into equal 25-meter lengths. Rewrite each "
        "fraction using the same pool-length slices before you add or subtract."
    ),
    ("fractions", "ice_skating"): (
        "Think of an ice-skating routine split into equal music sections for jumps, spins, "
        "and footwork. Match the slice sizes first so every piece fits one whole program."
    ),
    ("ratios", "kpop"): (
        "Think of packing a K-pop fan kit: if every 2 lavender lightsticks pair with 3 mint "
        "ones, doubling the kits doubles both colors together to keep the vibe balanced."
    ),
    ("ratios", "piano"): (
        "Like comparing 2 black keys to 3 white keys in a small keyboard group, a ratio "
        "stays balanced whenever you multiply or divide both sides by the same number."
    ),
    ("ratios", "pop_music"): (
        "Picture mixing upbeat pop anthems and cozy ballads on a playlist. If you shrink "
        "or grow the playlist, divide or multiply both song counts by the same number."
    ),
    ("ratios", "swimming"): (
        "Like a swim set with 3 freestyle laps for every 2 backstroke laps, keep the "
        "order straight and scale both strokes by the exact same multiplier."
    ),
    ("ratios", "ice_skating"): (
        "Imagine a skating costume with 4 silver sequins for every 3 blue ones. Simplify "
        "a ratio by dividing both counts by their biggest shared factor."
    ),
    ("percentages", "pop_music"): (
        "Percent means 'out of 100,' just like a 100-song streaming chart or a headphone "
        "battery bar. To use 25%, turn it into 0.25 or 25/100 before multiplying."
    ),
    ("percentages", "kpop"): (
        "Picture 100 fans voting in a K-pop encore poll. If 20% pick a song, that is 20 "
        "out of every 100 votes, so multiply the total by 0.20."
    ),
    ("percentages", "piano"): (
        "Think of setting a digital piano tempo slider to 80% speed while learning a tricky "
        "run. A 20% drop leaves 80% of the original speed, or 0.80 times the start."
    ),
    ("percentages", "swimming"): (
        "Imagine filling a 100-percent swim-practice progress bar. A 15% boost means you "
        "end up at 115% of your starting number, which is 1.15 times the original."
    ),
    ("percentages", "ice_skating"): (
        "Think of a 20% off sale on sparkly practice gloves at the rink pro shop. You "
        "either subtract 20% of the tag price or multiply the tag price by 0.80."
    ),
    ("algebra", "swimming"): (
        "Picture an equation like two balanced relay teams touching the wall at the exact "
        "same second. Whatever you subtract or divide on one side, do to the other side too."
    ),
    ("algebra", "piano"): (
        "Think of the equals sign like balancing your left and right hands on a piano "
        "duet. Undo extra added notes first, then divide equally to uncover mystery x."
    ),
    ("algebra", "kpop"): (
        "Treat x like a mystery photocard pack with the same number of cards inside each "
        "sealed sleeve. Peel off the loose bonus cards from both sides before dividing."
    ),
    ("algebra", "pop_music"): (
        "Imagine a concert ticket receipt where x is one mystery song-bundle price. "
        "Subtract the flat service fee from both sides first, then divide by the count."
    ),
    ("algebra", "ice_skating"): (
        "Balancing an equation is like holding a steady spiral on one skate edge. Keep "
        "both sides equal by doing the exact opposite step to undo what surrounds x."
    ),
    ("coordinate_geometry", "ice_skating"): (
        "Picture center ice as (0, 0). Always glide left or right along the x-axis first, "
        "then skate forward or back along the y-axis, like mapping a mirror-spin routine."
    ),
    ("coordinate_geometry", "kpop"): (
        "Think of the (x, y) grid as numbered tape marks on a K-pop dance stage. Center "
        "stage is (0, 0): move side to side for x, then toward or away from the crowd for y."
    ),
    ("coordinate_geometry", "piano"): (
        "Picture stepping sideways across piano keys for the x-value, then reading up or "
        "down the musical staff lines for the y-value. Sideways always comes first."
    ),
    ("coordinate_geometry", "pop_music"): (
        "Imagine a concert seating map with the soundboard at (0, 0). Walk across the "
        "aisle for x first, then count rows up or down for y to find the exact seat."
    ),
    ("coordinate_geometry", "swimming"): (
        "Picture the pool from above: lane numbers stretch across for x, and distance "
        "along the lane stretches up and down for y. Track one direction at a time."
    ),
}

# Seeded knowledge-base documents indexed into the persistent vector store.
LORE_AND_MATH_GUIDE_DOCS: tuple[dict[str, str], ...] = (
    {
        "doc_id": "guide-fractions-piano",
        "title": "Fractions and Piano Rhythm Guide",
        "topic": "fractions",
        "theme": "piano",
        "content": (
            "In the Piano Recital Hall, every rehearsal hour and musical measure can be "
            "split into fractions. To add or subtract unlike fractions, find the least "
            "common denominator, convert both fractions, and combine the numerators. "
            "To multiply fractions, multiply straight across top and bottom. To divide "
            "by a fraction, multiply by its reciprocal. Always simplify using the "
            "greatest common factor, just like trimming extra tied notes."
        ),
    },
    {
        "doc_id": "guide-ratios-kpop",
        "title": "Ratios and VELVET NOVA Stage Guide",
        "topic": "ratios",
        "theme": "kpop",
        "content": (
            "VELVET NOVA organizes lightsticks, photocards, and chorus counts with ratios. "
            "A ratio compares two quantities in a strict order, written a:b. For a "
            "part-to-whole problem, add the ratio parts (a + b) to find total equal "
            "shares, divide the total items by that sum to get one share, and multiply "
            "back. To simplify a ratio, divide both sides by their greatest common factor."
        ),
    },
    {
        "doc_id": "guide-percentages-pop",
        "title": "Percentages and Campus Radio Booth Guide",
        "topic": "percentages",
        "theme": "pop_music",
        "content": (
            "At the Starlight Radio Booth, DJ Zoe tracks pop-music polls, streaming jumps, "
            "and tour merch discounts using percentages. Percent means per hundred. "
            "For a discount of d%, multiply the original price by (1 - d/100). For a "
            "percent increase of p%, multiply by (1 + p/100). To reverse a discount and "
            "find the original price, divide the sale price by (1 - d/100)."
        ),
    },
    {
        "doc_id": "guide-algebra-swimming",
        "title": "Linear Equations and Aquatics Center Guide",
        "topic": "algebra",
        "theme": "swimming",
        "content": (
            "At the Starlight Aquatics Center, relay splits and lap goals form linear "
            "equations. Use inverse operations in reverse order to isolate x. If you see "
            "parentheses like a(x + b) = c, either distribute a first or divide both "
            "sides by a. When x appears on both sides, subtract the smaller x-term from "
            "both sides first, then undo addition or subtraction, and finally divide."
        ),
    },
    {
        "doc_id": "guide-coords-skating",
        "title": "Coordinate Geometry and Crystal Rink Map",
        "topic": "coordinate_geometry",
        "theme": "ice_skating",
        "content": (
            "The Crystal Ice Skating Rink uses a four-quadrant coordinate grid with center "
            "ice at (0, 0). Reflecting (x, y) across the x-axis gives (x, -y). Reflecting "
            "across the y-axis gives (-x, y). Moving right adds to x, left subtracts from "
            "x, up adds to y, and down subtracts from y. The midpoint of (x1, y1) and "
            "(x2, y2) is ((x1 + x2)/2, (y1 + y2)/2). A slope m = rise/run means each "
            "step of 'run' in x shifts y by 'rise'."
        ),
    },
    {
        "doc_id": "lore-showcase-timeline",
        "title": "Winter Showcase Backstage Timeline",
        "topic": "fractions",
        "theme": "pop_music",
        "content": (
            "The Crystal Encore Trophy was last seen on the velvet green room table at "
            "6:15 PM, right after the dress rehearsal of Luna Ray's pop-piano medley. "
            "By 6:25 PM it was gone, leaving only five numbered security-log puzzles "
            "linking the Piano Recital Hall, K-Pop Dance Studio, Radio Booth, Aquatics "
            "Center, and Crystal Ice Skating Rink. Nobody broke any locks, so the mystery "
            "is clearly a friendly backstage mix-up."
        ),
    },
    {
        "doc_id": "lore-rink-cubbies",
        "title": "Crystal Rink Bench and Locker Layout",
        "topic": "coordinate_geometry",
        "theme": "ice_skating",
        "content": (
            "Every padded cubby and warm-up bench around the Crystal Ice Skating Rink is "
            "labeled with an (x, y) coordinate tag from -12 to 12. The judges' table sits "
            "along the positive y-axis, the music speaker sits near the positive x-axis, "
            "and skaters mark spiral landings with erasable chalk coordinates during "
            "showcase choreography checks."
        ),
    },
    {
        "doc_id": "lore-velvet-nova-studio",
        "title": "VELVET NOVA Studio and Lightstick Notes",
        "topic": "ratios",
        "theme": "kpop",
        "content": (
            "Inside the mirrored K-Pop Dance Studio, the VELVET NOVA crew keeps bins of "
            "lavender and mint lightsticks, binders of holographic photocards, and a "
            "rehearsal camera that stamps the exact time of every 8-count run-through. "
            "Their encore stage combines a pop-synth remix with a live piano intro."
        ),
    },
)
