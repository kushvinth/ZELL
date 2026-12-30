/** A postcard from one agent: their own words, their face and where and when they wrote it. */
import { save } from "./api";
import { portraitImage } from "./portrait";

const INK = "#1b2328";
const FADED = "#5d6b73";
const RED = "#c2431b";

function wrap(pen: CanvasRenderingContext2D, text: string, width: number) {
  const lines: string[] = [];
  let line = "";
  for (const word of text.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (line && pen.measureText(next).width > width) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  return line ? [...lines, line] : lines;
}

async function picture(url: string) {
  const image = new Image();
  image.src = url;
  await image.decode();
  return image;
}

export async function postcard(card: {
  id: string;
  name: string;
  about: string;
  words: string;
  when: string;
  where: string;
  event: string;
}) {
  const canvas = Object.assign(document.createElement("canvas"), {
    width: 1500,
    height: 1000,
  });
  const pen = canvas.getContext("2d")!;
  await Promise.all([
    document.fonts.load("44px 'Newsreader Variable'"),
    document.fonts.load("500 26px 'Geist Variable'"),
  ]);
  const face = await picture(portraitImage(card.id, 480));
  const serif = "'Newsreader Variable', Georgia, serif";
  const sans = "'Geist Variable', system-ui, sans-serif";

  pen.fillStyle = "#fbf7ec";
  pen.fillRect(0, 0, 1500, 1000);
  pen.strokeStyle = "#d8d0bb";
  pen.lineWidth = 2;
  pen.strokeRect(36, 36, 1428, 928);
  pen.beginPath();
  pen.moveTo(930, 110);
  pen.lineTo(930, 890);
  pen.stroke();

  // The largest size at which their words still fit.
  pen.fillStyle = INK;
  let size = 58;
  let lines: string[] = [];
  do {
    size -= 2;
    pen.font = `${size}px ${serif}`;
    lines = wrap(pen, card.words, 760);
  } while (size > 24 && lines.length * size * 1.36 > 620);
  lines = lines.slice(0, Math.floor(620 / (size * 1.36)));
  lines.forEach((line, i) =>
    pen.fillText(line, 110, 150 + size + i * size * 1.36),
  );
  pen.font = `500 30px ${sans}`;
  pen.fillText(card.name, 110, 850);
  pen.font = `24px ${sans}`;
  pen.fillStyle = FADED;
  pen.fillText(card.about, 110, 888, 760);

  // The stamp, with its perforated edge.
  pen.fillStyle = "#fff";
  pen.fillRect(1130, 110, 270, 330);
  pen.fillStyle = "#fbf7ec";
  for (let i = 0; i <= 15; i++)
    for (const y of [110, 440]) {
      pen.beginPath();
      pen.arc(1130 + i * 18, y, 6, 0, 7);
      pen.fill();
    }
  for (let i = 1; i < 18; i++)
    for (const x of [1130, 1400]) {
      pen.beginPath();
      pen.arc(x, 110 + i * 18.3, 6, 0, 7);
      pen.fill();
    }
  pen.save();
  pen.beginPath();
  pen.rect(1152, 132, 226, 240);
  pen.clip();
  pen.fillStyle = "#e8eff2";
  pen.fillRect(1152, 132, 226, 240);
  pen.drawImage(face, 1140, 132, 250, 250);
  pen.restore();
  pen.fillStyle = INK;
  pen.font = `600 28px ${sans}`;
  pen.textAlign = "center";
  pen.fillText("ZELL", 1265, 412);

  // The postmark: where and when.
  pen.save();
  pen.translate(1090, 390);
  pen.rotate(-0.16);
  pen.strokeStyle = pen.fillStyle = RED;
  pen.globalAlpha = 0.82;
  pen.lineWidth = 4;
  for (const r of [92, 78]) {
    pen.beginPath();
    pen.arc(0, 0, r, 0, 7);
    pen.stroke();
  }
  pen.font = `600 24px ${sans}`;
  pen.fillText(card.when, 0, 4, 140);
  pen.font = `500 18px ${sans}`;
  pen.fillText(card.where, 0, 32, 130);
  pen.restore();

  pen.textAlign = "left";
  pen.fillStyle = INK;
  pen.font = `30px ${serif}`;
  wrap(pen, card.event, 420)
    .slice(0, 6)
    .forEach((line, i) => {
      const y = 610 + i * 52;
      pen.fillText(line, 980, y);
      pen.fillStyle = "#d8d0bb";
      pen.fillRect(980, y + 12, 420, 2);
      pen.fillStyle = INK;
    });

  const blob = await new Promise<Blob | null>((done) =>
    canvas.toBlob(done, "image/png"),
  );
  if (blob)
    save(
      `postcard-${card.name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-")}.png`,
      blob,
    );
}
