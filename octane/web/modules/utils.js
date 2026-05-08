const LOREM_WORDS = (
  'lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor incididunt ut labore et dolore magna aliqua ut enim ad minim veniam quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur excepteur sint occaecat cupidatat non proident sunt in culpa qui officia deserunt mollit anim id est laborum proin gravida nibh vel velit auctor aliquet aenean sollicitudin lorem quis bibendum auctor nisi elit consequat ipsum nec sagittis sem nibh id elit duis sed odio sit amet nibh vulputate cursus a sit amet mauris morbi accumsan ipsum velit nam nec tellus a odio tincidunt auctor a ornare odio sed non mauris vitae erat consequat auctor eu in elit class aptent taciti sociosqu ad litora torquent per conubia nostra per inceptos himenaeos sed pharetra lectus sed lacinia fermentum nunc'
).split(/\s+/);

export function genSample(words = 400) {
  const out = [];
  for (let i = 0; i < words; i++) {
    const base = LOREM_WORDS[(Math.floor(Math.random() * LOREM_WORDS.length))];
    const tag = (i % 23).toString(36);
    out.push(`${base}${tag}`);
  }
  return out.join(' ');
}

export function genStory(targetWords = 600) {
  const subjects = ['The lighthouse keeper', 'A wandering musician', 'The old scientist', 'A young cartographer', 'The night watchman', 'An exhausted runner', 'A quiet child', 'A stray cat'];
  const verbs = ['found', 'remembered', 'whispered to', 'followed', 'mapped', 'hid from', 'waited for', 'listened to'];
  const objects = ['a forgotten road', 'the last ferry', 'a tune from childhood', 'a message in the static', 'a secret harbor', 'a drifting cloud', 'a broken clock', 'a flicker of light'];
  const settings = ['at the edge of town', 'beneath a pale moon', 'on the winter pier', 'along the iron rails', 'under the radio tower', 'at low tide', 'beyond the fields', 'inside the silent museum'];
  const transitions = ['Meanwhile', 'By morning', 'That evening', 'Later', 'At last', 'After a while', 'In the distance', 'Unexpectedly'];
  const closers = ['It was enough for now.', 'No one else noticed.', 'The world kept turning.', 'They kept walking.', 'The water answered softly.', 'Nothing felt truly lost.'];
  const pick = arr => arr[Math.floor(Math.random()*arr.length)];
  let words = 0;
  const paras = [];
  while (words < targetWords) {
    const sentences = Math.max(3, Math.floor(Math.random()*4)+3);
    const parts = [];
    for (let s=0; s<sentences; s++) {
      const w = [pick(subjects), pick(verbs), pick(objects), pick(settings)];
      if (Math.random() < 0.4) w.unshift(pick(transitions)+',');
      let sent = w.join(' ');
      sent = sent.charAt(0).toUpperCase() + sent.slice(1) + '.';
      parts.push(sent);
      words += sent.split(/\s+/).length;
    }
    if (Math.random() < 0.5) { parts.push(pick(closers)); words += 4; }
    paras.push(parts.join('\n\n'));
  }
  return paras.join('\n\n');
}

export function hexToRgb(hex) {
  const m = /^#?([\da-f]{2})([\da-f]{2})([\da-f]{2})$/i.exec(hex || '');
  if (!m) return { r: 0, g: 255, b: 0 };
  return { r: parseInt(m[1], 16), g: parseInt(m[2], 16), b: parseInt(m[3], 16) };
}