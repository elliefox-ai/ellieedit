// Motley randomizer — Studio proof (2026-11-28).
//
// Pure roll logic: a master seed in, a cast of Goonies one-sentence
// characters out. No DOM, no fetch — the Studio panel in studio.js is
// the only caller. Ports the shape of SceneGen's Cast Bus + Character
// Roller (see ~/workspace/image_templates/motley-cast-schema.md §5):
//   - one colour, one fit, one signature item, one verb per character
//   - every character clause is an anchored full sentence, not a
//     fragment: "A woman wearing a teal vest ..., a pencil tucked in
//     a messy bun, is tasting a strawberry, eyes closed." The subject
//     noun is the anchor — text encoders do better with at least
//     basic semantic context (Alexander, 2026-11-28). The verb
//     renders as present-continuous/stative "is + verb phrase"
//     ("is tasting", "is hunched over a sandwich", "is slumped").
//   - distribution enforced at cast level: body type, persona, wardrobe
//     fit and signature item are drawn with NO repeats in a cast
//   - blocking assigned per slot: a pair interacting, the rest solo,
//     one detached watching (cast of 3+)
//   - deterministic: the same {mode, genre, castSize, seed} rolls the
//     same cast, every time, on every machine (sub-seeds are hashed
//     from "seed:slot", mirroring the Bus's blake2b split).
//
// Modes are data, not code (schema §1): serious / satire / babe /
// random, each a bundle of the Roller dials. Genre is single only in
// this proof (mix / nexus later). Cast size 1–8, default 5 — the
// ceiling is still an open decision (Alexander has not picked), so it
// is NOT hard-coded to 4 anywhere here.
//
// Deliberately left out of this proof: genre mix, profiles, the
// style-manager drawer, and per-slot reroll (Reroll re-rolls the
// whole cast with a fresh seed).
//
// Face scope (2026-12-24): `scope: 'face'` re-anchors each slot's
// sentence on facial description instead of outfit/blocking — bone
// structure, eyes, brows, hair, skin, expression/gaze, one signature
// mark. Still one anchored full sentence per character; the subject
// noun stays the anchor. Sub-seeds key the scope in
// ("motley:{seed}:{i}:face"), so a scope change with the same seed
// rolls a fresh-but-stable cast.

export const MOTLEY_MODES = ['serious', 'satire', 'babe', 'random'];
export const MOTLEY_GENRES = [
  'modern', 'fantasy', 'sci_fi', 'western', 'noir',
  'cyberpunk', 'historical', 'post_apocalyptic', 'mythology', 'steampunk',
];
export const MOTLEY_SCOPES = ['character', 'face', 'fdt'];
export const MOTLEY_MAX_CAST = 8;
export const MOTLEY_DEFAULT_CAST = 5;

// Mode bundles (schema §1). register/heat/consistency are carried so a
// future Comfy port can read them off the roll; the Studio proof uses
// them only to steer the banks (ordinary vs. daring fits, persona
// weighting for satire).
export const MOTLEY_MODE_BUNDLES = {
  serious: { register: 'authentic', heat: 'off', consistency: 0.9, personaWeights: {} },
  satire: { register: 'pulp', heat: 'off', consistency: 0.6, personaWeights: { charmer: 2, leader: 2, gala: 2 } },
  babe: { register: 'pulp', heat: 'flirty', consistency: 0.6, personaWeights: {} },
  random: { register: 'roll', heat: 'roll', consistency: 'roll', personaWeights: {} },
};

const COLOURS = [
  'mustard', 'teal', 'crimson', 'olive', 'lilac', 'rust',
  'navy', 'plum', 'forest green', 'ochre', 'dusty pink', 'charcoal',
];

// Ordinary everyday fits — concrete garments, no designer labels, no
// runway, no glamour (the Goonies rule).
const FITS = [
  'sweater over a button-up with plaid trousers',
  'Hawaiian shirt open over a tank with a denim skirt',
  'vest over a striped long-sleeve with grey sweatpants',
  'long open cardigan with wide-leg trousers',
  'cropped sweater with a pleated plaid skirt',
  'denim jacket over a striped tee with cargo pants',
  'flannel shirt with rolled sleeves and high-waisted jeans',
  'linen shirt with wide-leg trousers',
  'plaid shirt with overalls',
  'leather jacket over a floral dress',
  'zip-up tracksuit with white trainers',
  'tweed jacket with a plaid skirt',
  'hi-vis vest over a flannel shirt with work trousers',
  'scrubs under a denim jacket',
  'tie-dye hoodie with cargo pants and headphones',
  'sequin dress with a cropped jacket',
];

// Daring fits — babe mode only. Concrete garments, never the word
// "revealing": attitude + garment, at mainstream beer-ad level.
const DARING_FITS = [
  'cropped top with visible midriff and high-waisted shorts',
  'off-shoulder top with a slit skirt',
  'fitted tank with denim shorts',
  'halter top with wide-leg trousers',
  'knotted tie-dye top with a star-spangled yellow blaster',
  'majorette bodysuit with a cropped bolero jacket',
];

const SIGNATURE_ITEMS = [
  'a pencil tucked in a messy bun',
  'a hard hat under one arm',
  'a coffee cup in both hands',
  'a newspaper folded under one arm',
  'headphones around the neck',
  'a worn leather satchel',
  'a red bandana knotted at the neck',
  'chunky high-tops, laces undone',
  'knee socks with Mary Janes',
  'a tool belt with a tape measure',
  'a tote bag of apples',
  'jukebox tokens in one fist',
  'fuzzy slippers',
  'a stethoscope around the neck',
  'a fishing hat with lures',
  'a wristwatch checked twice',
];

const VERBS = [
  'perched on a dryer, sorting laundry',
  'leaning against the wall, reading the paper',
  'slumped on the bench, feet kicked out',
  'peering down the street, impatient',
  'hunched over a sandwich',
  'calling out to someone out of view',
  'laughing with the vendor over the counter',
  'tasting a strawberry, eyes closed',
  'haggling over tomatoes',
  'lacing a shoe, mid-laugh',
  'mid-release, following through on the lane',
  'asleep in the booth, coffee going cold',
  'on the phone by the jukebox',
  'staring out the window',
  'carrying a crate of apples',
  'gesturing with a tablet',
];

const BODY_TYPES = [
  'tall and lean', 'short and sturdy', 'broad-shouldered', 'petite',
  'lanky', 'stocky', 'curvy', 'wiry',
];

const PERSONAS = [
  'warrior', 'worker', 'scholar', 'healer', 'leader',
  'drifter', 'athlete', 'caregiver', 'charmer', 'gala',
];

const HAIR_COLOURS = [
  'black', 'brown', 'blonde', 'auburn', 'red', 'grey', 'platinum', 'dark brown',
];

const HAIR_LENGTHS = ['cropped', 'short', 'shoulder-length', 'long', 'tied back'];

// --- face-scope vocabulary (2026-12-24) --------------------------------
// Same Goonies rule: concrete, plain-word, no designer or poetic
// register. Cast 8 must roll without awkward repeats, so drawn banks
// carry 16+ entries. NO-REPEAT banks: FACE_STRUCTURE, EYES, BROWS,
// HAIR_STYLES, SIGNATURE_MARKS, FACE_VERBS (each 16 ≥ cast 8).
// FREE banks (may repeat within a cast, unavoidable at cast 8 with
// plain-word coverage): SKIN, HAIR_COLOURS (8 entries, wraps like the
// character scope).

const FACE_STRUCTURE = [
  'high cheekbones and a strong jaw', 'a round face with soft cheeks',
  'a long face with a square chin', 'sharp angular features',
  'a broad face with a wide forehead', 'a narrow face and pointy chin',
  'full cheeks and a small nose', 'a heart-shaped face',
  'heavy brows over deep-set eyes in a craggy face', 'a long nose and thin lips',
  'soft features and a round chin', 'a square jaw and hollow cheeks',
  'wide-set eyes in a flat plain face', 'a big nose over a wide mouth',
  'delicate features and a small chin', 'sunken cheeks and a prominent jaw',
];

const EYES = [
  'hazel eyes', 'dark brown eyes', 'pale grey eyes', 'bright green eyes',
  'narrow dark eyes', 'wide blue eyes', 'light brown eyes', 'deep-set black eyes',
  'almond amber eyes', 'watery blue eyes', 'small black eyes', 'upturned brown eyes',
  'hooded grey-green eyes', 'round dark eyes', 'pale blue eyes', 'one squint and one wide open eye',
];

const BROWS = [
  'strong straight brows', 'thin arched brows', 'thick dark brows',
  'brows plucked to thin lines', 'uneven bushy brows', 'fair almost-invisible brows',
  'brows with a scar through the left', 'heavy unibrow', 'high thin brows',
  'brows always half-raised', 'flat blunt brows', 'curved expressive brows',
  'brows powdery with age', 'tweezed-thin brows drawn back on', 'wide dark brows',
  'brows with a gap in the right one',
];

// Cut + texture; colour is drawn from HAIR_COLOURS so no-repeat holds
// on the style axis.
const HAIR_STYLES = [
  "a buzz cut", 'a messy shag', 'a tight bun', "a widow's peak over a bob",
  'box braids', 'a flat-top', 'a mullet grown out', 'cornrows with beads',
  'a pixie cut', 'frizzy shoulder-length hair', 'a ponytail pulled tight',
  'a blunt fringe over straight hair', 'curls piled under a scarf', 'a slicked-back undercut',
  'wavy hair past the shoulders', 'a braid over one ear',
];

const SKIN = [
  'weathered complexion', 'freckles across the nose', 'acne scarring on the cheeks',
  'a deep tan', 'pale freckled skin', 'dark smooth skin', 'sunburn across the forehead',
  'a flush across the cheeks', 'laugh lines around the mouth', 'a ruddy wind-burnt face',
  'olive skin', 'dry flaky skin around the nose', 'a beauty mark near the lip',
  'sweat-sheened skin', 'crow’s feet at the eyes', 'even unmarked skin',
];

const SIGNATURE_MARKS = [
  'a mole above the lip', 'a small scar through one brow', 'freckles on the shoulders of the face',
  'a cleft chin', 'a gap in the front teeth', 'a chipped tooth', 'a birthmark on the cheek',
  'a dimple on one side only', 'a nose ring in one nostril', 'a laugh line deeper on the left',
  'a burn scar at the temple', 'a hair lip scar, old and faint', 'a lazy eye that drifts when tired',
  'a widow’s peak everyone comments on', 'one ear not pierced', 'a hairy mole on the chin',
];

// Expressions / gazes — these take the verb slot as "is + phrase".
const FACE_VERBS = [
  'watching something off-frame', 'squinting into the sun', 'smirking at someone off-frame',
  'trying not to laugh', 'scowling at nothing in particular', 'mid-blink',
  'looking straight down the lens', 'glaring over the top of a newspaper',
  'listening harder than the face admits', 'blowing a stray hair off the forehead',
  'mid-sentence, mouth still open', 'looking away on purpose',
  'raising one brow', 'biting a lip, deciding', 'grinning with the whole face', 'yawning hugely',
];

// Satire: persona-flavoured expressions appended to the face-verb
// bank (a weighting, never a lock — same rule as daring fits).
const FACE_VERBS_SATIRE = [
  'wearing a politician’s handshake smile', 'holding court, chin up',
  'mugging for an unseen camera', 'turning on the charm, dimples out',
];

// Babe: flirty expressions appended to the face-verb bank.
const FACE_VERBS_BABE = [
  'smiling slow over one shoulder', 'smouldering at the lens',
  'giving the look that starts arguments', 'winking, lips barely parted',
];

// --- fdt scope (2026-12-24) --------------------------------------------
// facedetailer: ComfyUI dynamic-prompt templates stored VERBATIM from
// docs/fdt-templates-source.md (Alexander, 2026-12-24). Semantics, per
// that file's header: {a|b|c}=pick one; ":N.N" suffixes are literal
// emphasis passthrough (they sit OUTSIDE the braces in these
// templates); {n::|rest}=1-in-n chance ({|rest}=coin flip);
// {1::|X}=always X; nested groups parse by brace depth; commas inside
// alternatives are literal. Each group draws from its own
// deterministic stream keyed "motley:{seed}:{slot}:fdt:{groupPath}".
// The celebrity anchor (first group of each head) is dealt from a
// cast-level shuffled deck per gender — no repeats within a cast.

const FDT_MALE_HEAD = `({Arnold Schwarzenegger|Dwayne Johnson|Will Smith|Leonardo DiCaprio|Ken Watanabe|Idris Elba|Javier Bardem|Benedict Cumberbatch|Rami Malek|Dalai Lama|Nelson Mandela|Salvador Dalí|Barack Obama|Vin Diesel|Cillian Murphy|Keanu Reeves|Tom Hardy|Mahershala Ali|Mads Mikkelsen|Daniel Day-Lewis|Clint Eastwood|Morgan Freeman|Anthony Hopkins|Denzel Washington|George Clooney|Brad Pitt|James Dean|Chris Rock|Johnny Depp|Tom Hanks|Jackie Chan|Jet Li|Tony Leung|Chow Yun-Fat|Dev Patel|Oscar Isaac|Gael García Bernal|Willem Dafoe|Rowan Atkinson|Vincent Cassel|Michael Jordan|David Beckham|Freddie Mercury|David Bowie|Kanye West|Christopher Walken|Dennis Quaid|Michael J. Fox|Pierce Brosnan|Tom Cruise|Chris Evans|Eddie Murphy|Harrison Ford|Robbie Williams|John Stamos|John Legend|Kevin Bacon|Charlie Sheen|Sam Elliott|River Phoenix|Chris Pine|Harvey Keitel|Jack Nicholson|Danny DeVito|Al Pacino|Chris O'Donnell|Philip Seymour Hoffman|Bradley Whitford|Ice Cube|Alexander Skarsgård|Dustin Hoffman|Gary Oldman|Robin Williams|Owen Wilson|Robert Pattinson|Sylvester Stallone|Jimmy Smits|Freddie Prinze Jr.|Samuel L. Jackson|Mario Lopez|Mark-Paul Gosselaar|Donald Faison|Paul Rudd|Seth Green|Timothy Olyphant|Breckin Meyer|Robert Downey Jr.|Ryan Gosling|Bradley Cooper|Ken Jeong|Danny Pudi|Donald Glover|Joel McHale|Keith David|Randall Park|Luke Perry|Malcolm-Jamal Warner|Nick Kroll|Daryl Mitchell|Joseph Gordon-Levitt|Heath Ledger|French Stewart|Jon Hamm|Daveed Diggs|Kenan Thompson|Alec Baldwin|Jack McBrayer|Tracy Morgan|Chris Parnell|Will Forte|Jason Sudeikis|Will Arnett|James Marsden|Jack Black|Jordan Peele|Keegan-Michael Key|Bruce Campbell|Wendell Pierce|Patrick Warburton|Christian Slater|Jim Rash|John Michael Higgins|Colin Jost|Michael Che|Mikey Day|Bowen Yang|Seth Meyers|Nicholas Hoult|Gwilym Lee|Bayo Gbadamosi|Douglas Hodge|Matthew McConaughey|Ethan Embry|Bryan Cranston|Adam Driver|Michael Keaton|Brendan Fraser|Ryan Reynolds|Wesley Snipes|Andrew McCarthy|Rob Lowe|Emilio Estevez|Snoop Dogg|Post Malone|Pharrell Williams|Tyler the Creator|Kendrick Lamar|Lil Nas X|Ian McKellen|Patrick Stewart|Steve Buscemi|Christopher Lloyd|Lance Reddick|Shah Rukh Khan|Amitabh Bachchan|Rajinikanth|Donnie Yen|Ma Dong-seok|Lee Jung-jae|Diego Luna|Benicio del Toro|Wagner Moura|Pedro Pascal|Steve Harvey|Gordon Ramsay|Shaquille O'Neal|Gordon Liu|Steve Carell|John Krasinski|Fred Armisen|Bill Hader|Andy Samberg|John Mulaney|Pete Davidson|Rutger Hauer}:1.2)

male, masculine, {4::|{moustache|full beard|five o'clock shadow} facial hair,}`;

const FDT_FEMALE_HEAD = `({Kathy Ireland|Milana Vayntrub|Angelina Jolie|Oprah Winfrey|Michelle Yeoh|Lupita Nyong'o|Björk|Tilda Swinton|Frida Kahlo|Audrey Hepburn|Zendaya|Cate Blanchett|Priyanka Chopra|Serena Williams|Rihanna|Lady Gaga|Lucy Liu|Salma Hayek|Viola Davis|Megan Fox|Meryl Streep|Halle Berry|Zhang Ziyi|Penélope Cruz|Sophia Loren|Grace Kelly|Elizabeth Taylor|Marilyn Monroe|Beyoncé|Madonna|Cher|Naomi Campbell|Iman|Kate Moss|Gwendoline Christie|Anjelica Huston|Rossy de Palma|Sigourney Weaver|Jane Fonda|Aishwarya Rai Bachchan|Fan Bingbing|Deepika Padukone|Scarlett Johansson|Emma Stone|Awkwafina|Drew Barrymore|Whitney Houston|Mariah Carey|Natasha Lyonne|Mandy Moore|Anya Taylor-Joy|Alicia Silverstone|Britney Spears|Angela Bassett|Billie Piper|Jennifer Connelly|Charlize Theron|Brooke Shields|Brigitte Bardot|Bai Ling|Tia Carrere|Téa Leoni|Olivia Wilde|Margot Robbie|Lisa Bonet|Kelly LeBrock|Kelly Brook|Emily Browning|Pamela Anderson|Anna Nicole Smith|Ana de Armas|Gina Gershon|Zooey Deschanel|Carla Gugino|Cindy Crawford|Padma Lakshmi|Alex Wek|Neve Campbell|Jodie Foster|Renée Zellweger|Joey Lauren Adams|Uma Thurman|Cameron Diaz|Natalie Dormer|Anna Faris|Elisha Cuthbert|Gabrielle Anwar|Kate Winslet|Kate Upton|Alexandra Daddario|Dana Delany|Christina Ricci|Rooney Mara|Kristin Kreuk|Helena Bonham Carter|Phoebe Cates|Liv Tyler|Amanda Seyfried|Maisie Williams|Astrid Bergès-Frisbey|Cara Delevingne|Sarah Polley|Deborah Kara Unger|Alice Krige|Milla Jovovich|Vera Farmiga|Shannen Doherty|Keira Knightley|Leah Remini|Elisabeth Berkley|Tiffani Thiessen|Bridgette Wilson|Kristy Swanson|Stacey Dash|Brittany Murphy|Gillian Jacobs|Alison Brie|Taylor Swift|Hilary Duff|Brie Larson|Alecia Moore|Ruby Rose|Rae Dawn Chong|Natasha Leggero|Katharine McPhee|Blake Lively|Lea Michele|Geena Davis|Julia Roberts|Emma Roberts|Natalie Portman|Rachel Weisz|Lizzy Caplan|Gabrielle Union|Julia Stiles|Jane Krakowski|Tina Fey|Amy Sedaris|Lisa Kudrow|Natalie Imbruglia|Marsai Martin|Julia Louis-Dreyfus|Julianne Moore|Kristen Schaal|Chloë Grace Moretz|Elizabeth Banks|Katrina Bowden|Kiernan Shipka|Judy Greer|Aisha Tyler|Cristin Milioti|Dylan Gelula|Lauren Adams|Robin Riker|Anna Campbell|Maggie Wheeler|Cecily Strong|Nicole Richie|Tracey Wigfield|Briga Heelan|Jessica Walter|Vanessa Bayer|Melissa Villaseñor|Chloe Fineman|Heidi Gardner|Aidy Bryant|Morwenna Banks|Maya Rudolph|Casey Wilson|Sarah Silverman|Gilda Radner|Jenny Slate|Amy Poehler|Abby Elliott|Kristen Wiig|Nasim Pedrad|Kate McKinnon|Trish Stratus|Chyna|Ariana Grande|Stacy Keibler|Jan Hooks|Sarah Sherman|Naomi Watts|Ella Fanning|Amy Adams|Elisabeth Shue|Avril Lavigne|Thylane Blondeau|Phoebe Tonkin|Christina Hendricks|Kat Dennings|Beth Behrs|Sofía Vergara|Julie Bowen|Sarah Hyland|Ariel Winter|Jennifer Lawrence|Bo Derek|Pam Grier|Jessica Biel|Parker Posey|Susan Sarandon|Ally Sheedy|Demi Moore|Riley Reid|Mia Khalifa|Angela White|Abella Danger|Lana Rhoades|Adriana Chechik|Lexi Belle|Dani Daniels|Elsa Jean|Kira Noir|Gabbie Carter|Emily Willis|Eva Elfie|Mia Malkova|Nicole Aniston|Scarlit Scandal|Kyler Quinn|Charlotte Sins|Alina Lopez|Hazel Moore|Ashly Anderson|Kimmy Granger|Ava Addams|Cory Chase|Rae Lil Black|August Ames|Billie Eilish|Lizzo|Doja Cat|Cardi B|Nicki Minaj|SZA|Janelle Monáe|Grimes|FKA twigs|Helen Mirren|Judi Dench|Angela Lansbury|Eartha Kitt|Grace Jones|Lauren Bacall|Katharine Hepburn|Gong Li|Constance Wu|Sandra Oh|Mindy Kaling|Yuh-Jung Youn|Zhao Tao|Jennifer Lopez|Shakira|Eva Longoria|America Ferrera|Jenna Ortega|Rosario Dawson|Zoe Saldana|Jurnee Smollett|Florence Pugh|Melissa McCarthy|Maya Hawke|Quvenzhané Wallis|Amber Riley|Beth Ditto|Sevdaliza|Molly Ringwald|Penelope Ann Miller|Alicia Witt}:1.3)

female, feminine, {|{thick cat eyeliner|soft blush|light|natural-look|heavy|elegant} makeup}`;

// spacing normalized 2026-12-24; vocabulary unchanged (single space
// inserted where verbatim text ran two choice groups back-to-back).
const FDT_SHARED_FEATURES = `{1::|4::{1::|3::{wide-set|narrow|large|upturned|downturned}} {blue|green|brown|dark|grey|amber|hazel|pale grey|storm grey|near-black|deep brown|light green|moss green|ice blue|navy|teal-grey|copper-brown|mismatched} eyes,} {1::|4::{straight|2::flat|2::curved|low|high|thin|soft arch|sparse} eyebrows,} {1::|4::({large|rounded|small|crooked|hooked|button|upturned|wide|aquiline|petite|prominent|snub|bulbous|slender} nose:1.3),}
{1::|4::{strong|soft|square|rounded|angular|sharp|defined|gentle|jutting|narrow|broad|receding} jawline,} {1::|4::{high|prominent|soft|hollow|full|sculpted|flat|sunken|wide-set} cheekbones,} {1::|4::{high|low|wide|prominent|large|small|narrow|sloped} {brow|forehead},}
{1::|4::{full|thin|pouty|wide|small|lush|asymmetric|downturned} lips,} {1::|4::{round|oval|square|diamond|long|heart-shaped|rectangular} face shape,}
{4::|with a distinct {East Asian|West African|Northern European|South Asian|Southeast Asian|Middle Eastern|Indigenous Mesoamerican|Polynesian|mixed heritage} facial structure}.

{1::|3::with {2::dimples|2::a dusting of freckles across nose and cheeks|full freckles|a beauty mark|a small mole near the eye|a faint birthmark|a subtle cleft chin|faint laugh lines|a small gap between the front teeth|slightly sun-weathered skin}} {40::|a faint thin scar across the eyebrow|a small, faded scar on the cheek|a faint scar line through the upper lip|a subtle scar along the jaw|an old, barely-visible healed nose break}`;

const FDT_EXPRESSION = `Depicted (expressively:1.1) {1::smiling, {|{slight crinkle around the eyes|one corner of mouth slightly higher|soft crow's feet forming|cheeks slightly lifted|eyes slightly narrowed in warmth|slight dimple forming|lips slightly parted in mid-smile}}|1::smug, smirking, eyebrow cocked, {|{one eyebrow distinctly higher|lip curled slightly on one side|slight compression of lips|eyes slightly narrowed with amusement|faint tension at jaw|nostrils slightly raised}}|3::calm, stoic, thoughtful, {|{jaw slightly set|eyes slightly downcast|lips pressed together subtly|brow slightly furrowed in contemplation|subtle tension at temple|gaze soft and unfocused|slight compression at corners of mouth|nostrils relaxed and still}}|2::intense, focused, serious, {|{eyes slightly narrowed with focus|brow furrowed slightly|jaw clenched subtly|nostrils slightly flared|lips pressed thin|slight tension in lower eyelids|one eyebrow slightly lower}}|1::amused, lopsided smile, relaxed calm eyes, {|{one corner of mouth higher|slight crinkle on one side|eyes slightly squinted with warmth|lip slightly curled on one side|faint exhale through nose|subtle asymmetry in brow height}}|1::delighted, cheerful, light smile, happy eyes, {|{eyes slightly crinkled|cheeks noticeably raised|slight parting of lips|brow slightly lifted|crow's feet visible|slight squint from genuine warmth}}|2::grinning, teeth showing, {|{wide crinkle around eyes|cheeks pushed up high|nose slightly scrunched|brow lifted in delight|one side of grin wider|eyes slightly squeezed}}|2::confused, eyebrow raised, {|{one eyebrow sharply higher|slight furrow between brows|mouth slightly off-center|nostrils slightly widened|eyes searching, slightly unfocused|lips slightly parted in uncertainty}}|2::curious, eyes wide, eyebrows raised, {|{both brows slightly lifted|lips slightly parted|eyes bright and searching|nostrils slightly flared in interest|faint parting of lips|slight squint of curiosity}}|2::sad, sad eyes, pout, {|{outer corners of eyes slightly drooping|lower lip slightly pushed out|brow slightly angled upward in center|slight hollow under eyes|corners of mouth slightly down|eyelids slightly heavy}}|1::flirting, lips pursed, {|{one eyebrow slightly raised|eyes slightly lidded|corner of mouth slightly curled|slight asymmetry in lip press|lower lip slightly forward|gaze slightly averted then back}}|2::talking, mouth open mid-word, {|{lips mid-word, slightly asymmetrical|one eyebrow slightly raised in emphasis|jaw slightly open|nostrils slightly widened with breath|eyes focused off-frame|slight animation in brow|teeth visible}}|1::dreamy, eyes half-closed,{|{lashes lowered softly|slight upturn at corners of mouth|brow relaxed and smooth|eyes slightly unfocused|gentle parting of lips|soft tension in lower lids}}|2::bored, unimpressed, flat affect, {|{eyelids heavy and half-lowered|corners of mouth flat and still|gaze drifting past camera|jaw slightly slack|brow smooth and untroubled|slow blink mid-motion}}|2::annoyed, irritated, tight-lipped, {|{brow pulled down and tight|lips pressed into a thin line|jaw set with tension|nostrils slightly flared|eyes narrowed with impatience|slight tilt of the head}}|2::skeptical, doubtful, one eyebrow raised, {|{one brow arched high, the other flat|mouth pulled slightly to one side|eyes narrowed with scrutiny|chin tucked slightly|slight tension at the corner of the mouth}}|2::determined, resolute, jaw set, {|{jaw pushed slightly forward|eyes locked and steady|brow low and even|lips pressed flat|nostrils slightly widened with breath}}|1::wistful, nostalgic, distant gaze, {|{eyes soft and unfocused|faint downward curve at the mouth|brow relaxed but slightly raised at the center|gaze angled up and away|slow exhale visible in the shoulders}}|2::exhausted, weary, heavy-lidded, {|{eyelids drooping|mouth slightly slack|shoulders low|faint shadow of a frown|brow smooth from fatigue rather than tension}}|3::{laughing, mouth open wide, {|{eyes squeezed shut with joy|eyes wide and sparkling|nose scrunched up|cheeks bunched high}}, {|{crow's feet deep|brow lifted high|one eye slightly more closed}}|surprised, mouth agape, {|{both brows high|eyes wide and round|nostrils flared|slight gasp visible|skin around eyes tightened}}|wincing, wrinkling nose, {|{nose deeply creased|eyes squeezed partially shut|brow pulled down and together|upper lip raised|cheeks bunched toward eyes|tension at jaw}}|stifled laughter, lips compressed,lower eyelids raised, {|{slight tremor at corner of mouth|nostrils flaring with held breath|eyes slightly squinted|cheeks trembling slightly|brow slightly lifted}}|playful, lopsided expression, {|{one side of mouth higher|one eye slightly more squinted|brow asymmetrically raised|nose slightly wrinkled on one side|slight tongue visible at corner of mouth}}|winking one eye, {|{mouth open with lip curled up|with a lopsided grin}}, {|{opposite brow raised|cheek lifted on winking side|slight crinkle around closed eye}}|almost crying, eyes glistening, {|{lower eyelids trembling slightly|brow angled sharply upward in center|lip slightly quivering|chin slightly creased|nostrils flaring with emotion}}|exasperated, eyes rolling up, {|{compressed lips, tight mouth|eyelids dramatically lifted then dropped|brow sharply knit then released|jaw slightly slack|one brow raised higher}}}|3::{shouting, mouth wide, {|{eyes squeezed shut|eyes wide and intense|veins at temple slightly visible|nostrils fully flared|brow deeply furrowed|jaw stretched wide}}|hollaring, mouth wide, eyes {|{squeezed shut with intensity|wide and wild|brow deeply contracted|face reddened slightly|teeth fully bared}}|silly, puffing cheeks, {|{eyes crossed slightly|brow raised high|lips pursed around puff|cheeks rounded and taut|nose scrunched}}|goofy, confused and bashful expression, {|{one eyebrow up, one down|mouth slightly open and off-center|eyes darting|cheeks slightly flushed|lopsided sheepish grin}}|high or drunk, eyes a little unfocused, relaxed smile, heavy-lidded eyes, {|{slight parting of lips|one eyelid drooping more than the other|mouth slightly slack|brow completely smooth|faint asymmetric smile}}|playful, silly expression, mouth open, {|{tongue slightly out|eyes wide with mischief|nose wrinkled|grin lopsided and open}}|awkward, embarrassed, shy, {|{eyes averted slightly|cheeks slightly flushed|half-smile that doesn't commit|brow slightly knit|lips pressed with corner trying to rise}}|intimidated, knitted brow, pensive, fearful, {|{brows pulled together and down|eyes slightly widened with tension|lips pressed tight|nostrils slightly flared with fear|slight sweat at temple|jaw clenched}}|cringing, squinting partially,{|{nose deeply wrinkled|one eye more closed than other|mouth pulled to one side|brow contracted asymmetrically|upper lip raised on one side}}|mid-sneeze, mouth open, {|{eyes squeezed shut|nose deeply creased|upper lip drawn up|nostrils flared wide|brow deeply contracted}}|aroused, flirtatious, flirty, half-lidded eyes, {|{lips slightly parted and full|brow slightly arched|one corner of mouth curled|cheeks slightly flushed|eyes soft and heavy}}|ahegao expression with eyes crossed and tongue out, {|{brow lifted in exaggerated bliss|cheeks flushed|mouth wide and loose|eyes rolled upward}}}}. Their expression is emphasized and deliberate, with subtle microexpressive detail.`;

// Anchor lists extracted from the verbatim heads (the first
// top-level group of each).
function fdtSplitAlts(src) {
  const alts = [];
  let depth = 0, cur = '';
  for (const ch of src) {
    if (ch === '{') { depth++; cur += ch; }
    else if (ch === '}') { depth--; cur += ch; }
    else if (ch === '|' && depth === 0) { alts.push(cur); cur = ''; }
    else cur += ch;
  }
  alts.push(cur);
  return alts;
}
function fdtFirstGroupAlts(tpl) {
  const s = tpl.indexOf('{');
  let depth = 1, j = s + 1;
  while (j < tpl.length && depth > 0) {
    if (tpl[j] === '{') depth++;
    else if (tpl[j] === '}') depth--;
    j++;
  }
  return fdtSplitAlts(tpl.slice(s + 1, j - 1)).map(a => a.trim());
}
const FDT_ANCHORS = {
  male: fdtFirstGroupAlts(FDT_MALE_HEAD),
  female: fdtFirstGroupAlts(FDT_FEMALE_HEAD),
};

// Dynamic-prompt evaluator. "base" is the rng key prefix
// ("motley:{seed}:{slot}:fdt"); "path" accumulates the group path and
// each group gets its own deterministic stream:
// hash53(base + ':' + path). n::-prefixed alternatives roll 1-in-n;
// passing ones replace the pool (the unprefixed alternatives — often
// just "" — are the fallback), so {4::|X} fires exactly 1-in-4 and
// {1::|X} always. ":N.N" after a group is literal passthrough text.
function fdtEval(src, base, path, state) {
  let out = '';
  let child = 0;
  let i = 0;
  while (i < src.length) {
    if (src[i] !== '{') { out += src[i++]; continue; }
    let depth = 1, j = i + 1;
    while (j < src.length && depth > 0) {
      if (src[j] === '{') depth++;
      else if (src[j] === '}') depth--;
      j++;
    }
    const inner = src.slice(i + 1, j - 1);
    const groupPath = path + '/' + (child++);
    let picked;
    if (state && state.anchor && !state.anchorUsed) {
      picked = state.anchor;
      state.anchorUsed = true;
    } else {
      const rng = mulberry32(hash53(base + ':' + groupPath)[0]);
      // A bare "n::" alternative gates EVERY following alternative in
      // the group ({4::|X} = X at 1-in-4, "" fallback; {160::|a|b|c}
      // = each mark at 1-in-160). "n::content" passes at 1-in-n into
      // the chance pool. If any plain alternative carries real content
      // (e.g. {straight|2::flat|...}), chance passers join it uniformly
      // (ComfyUI pool-inclusion); otherwise the chance pool REPLACES
      // the all-empty fallback ({4::|X} fires exactly 1-in-4).
      let pending = 1;
      const strong = [];
      const weak = [];
      let hasWeakContent = false;
      for (const alt of fdtSplitAlts(inner)) {
        const m = /^\s*(\d+)::/.exec(alt);
        const body = m ? alt.slice(m[0].length) : alt;
        if (m && body === '') { pending = Number(m[1]); weak.push(''); continue; }
        const gate = (m ? Number(m[1]) : 1) * pending;
        if (gate > 1) { if (rng() < 1 / gate) strong.push(body); }
        else if (m) { strong.push(body); }
        else { weak.push(body); if (body.trim() !== '') hasWeakContent = true; }
      }
      const pool = strong.length && hasWeakContent ? [...weak, ...strong]
        : strong.length ? strong : weak;
      picked = pool[Math.floor(rng() * pool.length)] || '';
    }
    // spacing normalization 2026-12-24: a single space between an
    // expanded group and adjacent template text / neighboring groups
    // where the verbatim text lacked it (intended compounds live
    // inside single alternatives, so they are unaffected).
    let piece = fdtEval(picked, base, groupPath, state);
    if (/\w$/.test(out) && /^\w/.test(piece)) out += ' ';
    out += piece;
    i = j;
  }
  return out;
}

// Whitespace cleanup: collapse doubled spaces, strip space before
// "," and ".", drop commas glued to a full stop (",." / ", .") and
// doubled commas, trim lines, drop empties.
function fdtClean(text) {
  return text.replace(/[ \t]{2,}/g, ' ').replace(/ ,/g, ',').replace(/ \./g, '.')
    .replace(/,{2,}/g, ',').replace(/,(?=\s*\.)/g, '')
    .split('\n').map(l => l.trim()).filter(l => l && !/^[.,;:\s]+$/.test(l)).join('\n');
}
// --- deterministic RNG -------------------------------------------------
// mulberry32 over a cyrb53 hash: same seed string -> same stream, on
// every machine (no Math.random anywhere in the roll path).

function hash53(str, seed = 0) {
  let h1 = 0xdeadbeef ^ seed, h2 = 0x41c6ce57 ^ seed;
  for (let i = 0; i < str.length; i++) {
    const ch = str.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
  return [h2 >>> 0, h1 >>> 0];
}

function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Shuffled copy of an array under a seeded rng (Fisher–Yates).
function shuffled(arr, rng) {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function pick(arr, rng) {
  return arr[Math.floor(rng() * arr.length)];
}

// Weighted pick: entries [value, weight]; satire weights charmer /
// leader / gala 2× (schema §1) — a weighting, never a lock.
function weightedPick(entries, rng) {
  let total = 0;
  for (const [, w] of entries) total += w;
  let r = rng() * total;
  for (const [v, w] of entries) {
    r -= w;
    if (r <= 0) return v;
  }
  return entries[entries.length - 1][0];
}

export function clampCastSize(n) {
  const v = Number.isFinite(Number(n)) ? Math.floor(Number(n)) : MOTLEY_DEFAULT_CAST;
  return Math.min(MOTLEY_MAX_CAST, Math.max(1, v));
}

export function resolveMode(mode, rng) {
  if (mode === 'random') return pick(['serious', 'satire', 'babe'], rng);
  return MOTLEY_MODES.includes(mode) ? mode : 'serious';
}

// Roll one cast. Returns { mode, genre, castSize, seed, subject, brief,
// text, slots }. `text` is the full rolled context prompt; `brief` is
// the one-line summary shown in the panel (no newlines).
// `subject` is the cast's subject noun ("woman" default — v1 motley
// casts are women unless the mode/genre says otherwise; "man" is the
// only other accepted value, anything else falls back to "woman").
// Every slot composes to an anchored sentence:
//   "A {subject} wearing {a|an} {colour} {silhouette}, {signature item}, is {verb}"
export function rollMotleyCast({ mode = 'serious', genre = 'modern', castSize = 5, seed = 0, subject = 'woman', scope = 'character', gender = 'mixed' } = {}) {
  const n = clampCastSize(castSize);
  const subjectNoun = subject === 'man' ? 'man' : 'woman';
  const scopeId = MOTLEY_SCOPES.includes(scope) ? scope : 'character';
  const masterSeed = Number.isFinite(Number(seed)) ? Math.floor(Number(seed)) >>> 0 : 0;
  const modeRng = mulberry32(hash53(`motley:${masterSeed}:mode`)[0]);
  const resolved = resolveMode(mode, modeRng);
  const bundle = MOTLEY_MODE_BUNDLES[resolved];
  const genreId = MOTLEY_GENRES.includes(genre) ? genre : 'modern';

  // Face scope keys its own banks (and slot streams) under "face" so
  // a scope change with the same seed rolls fresh-but-stable.
  const key = p => scopeId === 'face' ? `motley:${masterSeed}:face:${p}`
    : scopeId === 'fdt' ? `motley:${masterSeed}:fdt:${p}`
    : `motley:${masterSeed}:${p}`;

  // Distribution: shuffle each axis once, deal in slot order — no
  // repeats in a cast, and a reroll of one slot (later) cannot move
  // the others because each slot's stream is keyed by its own index.
  const slotRng = i => mulberry32(hash53(key(String(i)))[0]);
  const colours = shuffled(COLOURS, mulberry32(hash53(key('colours'))[0]));
  const bodies = shuffled(BODY_TYPES, mulberry32(hash53(key('bodies'))[0]));
  const items = shuffled(SIGNATURE_ITEMS, mulberry32(hash53(key('items'))[0]));
  const hairs = shuffled(HAIR_COLOURS, mulberry32(hash53(key('hair'))[0]));
  const fitBank = resolved === 'babe' ? [...FITS, ...DARING_FITS] : FITS;
  const fits = shuffled(fitBank, mulberry32(hash53(key('fits'))[0]));
  // Verbs are dealt from a shuffled bank too — the same verb twice in
  // one cast reads as a copy error, and the bank (16) covers cast 8.
  const verbBank = scopeId === 'face'
    ? resolved === 'babe' ? [...FACE_VERBS, ...FACE_VERBS_BABE]
      : resolved === 'satire' ? [...FACE_VERBS, ...FACE_VERBS_SATIRE]
      : FACE_VERBS
    : VERBS;
  const verbs = shuffled(verbBank, mulberry32(hash53(key('verbs'))[0]));

  // Personas: satire weights charmer/leader/gala, otherwise a plain
  // shuffle — no repeats either way while the cast fits in the bank.
  // The weighted lead is swapped into slot 1, never overwritten in,
  // so the shuffle's no-repeat still holds.
  const personaPool = shuffled(PERSONAS, mulberry32(hash53(key('personas'))[0]));
  if (resolved === 'satire') {
    const weighted = PERSONAS.map(p => [p, bundle.personaWeights[p] || 1]);
    const lead = weightedPick(weighted, mulberry32(hash53(key('lead'))[0]));
    const at = personaPool.indexOf(lead);
    [personaPool[0], personaPool[at]] = [personaPool[at], personaPool[0]];
  }

  // Blocking: slots 1–2 interact as a pair; one slot (of 3+) is
  // detached, watching; the rest are solo, absorbed in their own thing.
  const detachedSlot = n >= 3
    ? 2 + Math.floor(mulberry32(hash53(key('detached'))[0])() * (n - 2))
    : -1;

  // Face banks: structure/eyes/brows/styles/marks no-repeat; skin and
  // hair colour free (see bank notes above).
  const structures = shuffled(FACE_STRUCTURE, mulberry32(hash53(key('structure'))[0]));
  const eyes = shuffled(EYES, mulberry32(hash53(key('eyes'))[0]));
  const brows = shuffled(BROWS, mulberry32(hash53(key('brows'))[0]));
  const styles = shuffled(HAIR_STYLES, mulberry32(hash53(key('styles'))[0]));
  const skins = shuffled(SKIN, mulberry32(hash53(key('skin'))[0]));
  const marks = shuffled(SIGNATURE_MARKS, mulberry32(hash53(key('marks'))[0]));

  // fdt gender preference: 'mixed' (default) is a seeded 50/50 per slot.
  const genderPref = scopeId === 'fdt' && (gender === 'male' || gender === 'female') ? gender : 'mixed';
  const slots = [];
  for (let i = 0; i < n; i++) {
    const rng = slotRng(i);
    const blocking = n === 1 ? 'solo'
      : i < 2 ? (i === 0 ? 'pair_with_2' : 'pair_with_1')
      : i === detachedSlot ? 'detached' : 'solo';
    const slot = {
      slot: i + 1,
      seed: hash53(key(String(i)))[0],
      blocking,
      genre: genreId,
      subject: subjectNoun,
      colour: colours[i % colours.length],
      silhouette: fits[i % fits.length],
      fitQuirk: fits[i % fits.length],
      signatureItem: items[i % items.length],
      verb: verbs[i % verbs.length],
      bodyType: bodies[i % bodies.length],
      persona: personaPool[i % personaPool.length],
      hair: {
        length: pick(HAIR_LENGTHS, rng),
        colour: hairs[i % hairs.length],
      },
    };
    if (scopeId === 'fdt') {
      // facedetailer: dynamic-prompt expansion per slot. Gender: 'mixed'
      // is a seeded 50/50 per slot; the anchor is dealt from a cast-level
      // no-repeat deck per gender; everything else is independent per
      // slot with its own group stream.
      const gRng = mulberry32(hash53(`motley:${masterSeed}:${i}:fdt:gender`)[0]);
      const g = genderPref === 'mixed' ? (gRng() < 0.5 ? 'male' : 'female') : genderPref;
      const deck = shuffled(FDT_ANCHORS[g], mulberry32(hash53(`motley:${masterSeed}:fdt:anchors:${g}`)[0]));
      const base = `motley:${masterSeed}:${i}:fdt`;
      // Anchorless slots: a seeded 1-in-4 per slot goes anchor-free —
      // line 1 emits nothing, so the face rides the roulette without a
      // celebrity anchor (anchors stay the dominant mode).
      const anchorless = mulberry32(hash53(`${base}:anchorless`)[0])() < 0.25;
      const headTpl = g === 'female' ? FDT_FEMALE_HEAD : FDT_MALE_HEAD;
      let raw;
      if (anchorless) {
        const body = headTpl.slice(headTpl.indexOf('\n\n') + 2);
        raw = fdtEval(body, base, 'body', null);
      } else {
        raw = fdtEval(headTpl, base, '', { anchor: deck[i], anchorUsed: false });
      }
      raw += '\n' + fdtEval(FDT_SHARED_FEATURES, base, 'shared', null)
        + '\n' + fdtEval(FDT_EXPRESSION, base, 'expr', null);
      slot.gender = g;
      slot.anchor = anchorless ? null : deck[i];
      slot.anchorless = anchorless;
      slot.fdt = fdtClean(raw);
      slot.sentence = slot.fdt;
    } else if (scopeId === 'face') {
      slot.face = {
        structure: structures[i % structures.length],
        eyes: eyes[i % eyes.length],
        brows: brows[i % brows.length],
        hairStyle: styles[i % styles.length],
        hairColour: hairs[i % hairs.length],
        skin: skins[i % skins.length],
        mark: marks[i % marks.length],
      };
      // Anchored face sentence: subject noun first, then the face
      // clause stack, expression/gaze in the verb slot as "is +
      // phrase", signature mark as the closing detail. Outfit and
      // blocking banks are deliberately absent.
      const f = slot.face;
      slot.sentence = `A ${slot.subject} with ${f.structure}, ${f.eyes} under ${f.brows}, ${f.hairColour} hair in ${f.hairStyle}, ${f.skin}, is ${slot.verb}, ${f.mark}`;
    } else {
    // Anchored sentence (2026-11-28): a subject noun first, then the
    // fit, then the signature item, then the verb as "is + verb
    // phrase" — never a bare fragment. The "is" governs the whole
    // verb phrase, stative entries included ("is perched", "is
    // slumped", "is hunched", "is asleep", "is mid-release").
    const article = /^[aeiou]/i.test(slot.colour) ? 'an' : 'a';
    slot.sentence = `A ${slot.subject} wearing ${article} ${slot.colour} ${slot.silhouette}, ${slot.signatureItem}, is ${slot.verb}`;
    }
    slots.push(slot);
  }

  const sentences = slots.map(s => s.sentence).join(scopeId === 'fdt' ? '\n\n' : '; ');
  const framing = scopeId === 'character'
    ? 'full body, candid, caught mid-moment, vibrant saturated colour, clean normalized light.'
    : 'portrait framing, head and shoulders, candid, caught mid-expression, vibrant saturated colour, clean normalized light.';
  const text = `A motley cast of ${n} in ${genreId}, ${resolved} mode: ${sentences}. `
    + `Two interact directly, one does their own thing, one stands apart — ${framing}`;
  const scopeTag = scopeId === 'face' ? ' · face' : scopeId === 'fdt' ? ' · facedetailer' : '';
  const brief = `${n} characters · ${genreId} · ${resolved}${scopeTag} · seed ${masterSeed}`;
  return { mode: resolved, genre: genreId, castSize: n, seed: masterSeed, subject: subjectNoun, scope: scopeId, gender: scopeId === 'fdt' ? genderPref : undefined, brief, text, slots };
}
