import { Plugin } from "@opencode/plugin/tui"
import { useTerminalDimensions, useKeyboard } from "@opentui/solid"
import { RGBA, parseColor } from "@opentui/core"
import { createMemo, createSignal, For, Show } from "solid-js"

type Context = Parameters<Parameters<typeof Plugin.define>[0]["setup"]>[0]

// [logo-editor] managed block — edit via editor.html
const GLYPHS: Record<string, [string, string, string]> = {
  A: ["▄bb▄", "█▄▄█", "█TT█"],
  V: ["█  ░█", "l▌ l▌", " l▄▌ "],
  C: ["▄bbb", "█   ", "▀▄▄▄"],
  O: ["█bb█", "█  █", "█▄▄█"],
  D: ["█bb▄", "█  █", "█▄▄▀"],
  E: ["█bbb", "█bb ", "█▄▄▄"]
}

const WORD = "AVACODE"
const ROWS = [0, 1, 2].map((i) => WORD.split("").map((c) => GLYPHS[c][i]).join(" "))
const SPLIT = 15
const PAD = 2
const COVER_WIDTH = 39
// [/logo-editor]

const SHADE: Record<string, number> = { "░": 0.25, "▒": 0.5, "▓": 0.75 }
// lowercase: solid glyph + glow background (half solid / half glow)
// uppercase: glyph drawn in the glow color itself (half empty / half glow)
const COMPOSITE: Record<string, { char: string; a: number; fg?: boolean }> = {
  t: { char: "▄", a: 0.25 },
  b: { char: "▀", a: 0.25 },
  l: { char: "▐", a: 0.25 },
  r: { char: "▌", a: 0.25 },
  T: { char: "▀", a: 0.25, fg: true },
  B: { char: "▄", a: 0.25, fg: true },
  L: { char: "▌", a: 0.25, fg: true },
  R: { char: "▐", a: 0.25, fg: true },
}
const BOTTOM_ANCHORED = new Set(["▄", "▗"])
const TOP_ANCHORED = new Set(["▀", "▝"])

function tinted(fg: unknown, bg: unknown, a: number): string {
  const f = parseColor(fg as never)
  const b = parseColor(bg as never)
  const mix = (x: number, y: number) => Math.round((y * (1 - a) + x * a) * 255)
  return "#" + [mix(f.r, b.r), mix(f.g, b.g), mix(f.b, b.b)]
    .map((v) => Math.max(0, Math.min(255, v)).toString(16).padStart(2, "0")).join("")
}

function LogoOverlay(props: { context: Context }) {
  const dimensions = useTerminalDimensions()
  const route = createMemo(() => props.context.ui.router.current())
  const accent = props.context.theme.text.feedback?.info?.base ?? props.context.theme.text.base
  const base = props.context.theme.text.base
  const background = props.context.theme.background.base
  const left = () => Math.ceil((dimensions().width - COVER_WIDTH) / 2)
  const visible = () => dimensions().height >= 12 && dimensions().width >= COVER_WIDTH + 4

  // The prompt's slash-command autocomplete draws above this overlay and exposes
  // no state to plugins, so track key events and keep a small model of the prompt
  // input: the menu opens when "/" is typed into an empty prompt and closes on
  // submit, escape, or deleting back past the leading "/".
  const [slashOpen, setSlashOpen] = createSignal(false)
  const [inputLen, setInputLen] = createSignal(0)
  useKeyboard((key) => {
    if (route()?.type !== "home") return
    const name = key.name ?? ""
    const seq = key.sequence ?? ""
    const printable = seq.length === 1 && seq >= " " && !key.ctrl && !key.meta
    if (name === "escape" || name === "return" || name === "enter" || (key.ctrl && (name === "c" || name === "u" || name === "d"))) {
      setSlashOpen(false)
      setInputLen(0)
      return
    }
    if (name === "backspace" || name === "delete") {
      if (slashOpen() && inputLen() <= 1) setSlashOpen(false)
      setInputLen((n) => Math.max(0, n - 1))
      return
    }
    if (!printable) return
    if (seq === "/" && inputLen() === 0) setSlashOpen(true)
    setInputLen((n) => n + 1)
  })

  const runs = createMemo(() => {
    const grid = ROWS.map((row) => [...row])
    const info = grid.map((cells, r) =>
      cells.map((ch, c) => {
        const color = c < SPLIT ? accent : base
        const shade = SHADE[ch]
        const comp = COMPOSITE[ch]
        if (shade) return { fg: color as unknown, bg: tinted(color, background, shade), text: " " }
        if (comp?.fg) return { fg: tinted(color, background, comp.a) as unknown, bg: undefined, text: comp.char }
        if (comp) return { fg: color as unknown, bg: tinted(color, background, comp.a), text: comp.char }
        const above = r > 0 ? grid[r - 1][c] : ""
        const below = r < 2 ? grid[r + 1][c] : ""
        const nb = SHADE[below]
        const na = SHADE[above]
        if ((BOTTOM_ANCHORED.has(ch) && nb) || (TOP_ANCHORED.has(ch) && na)) {
          return { fg: color as unknown, bg: tinted(color, background, nb ?? na), text: ch }
        }
        return { fg: color as unknown, bg: undefined, text: ch }
      }),
    )
    return info.map((row) => {
      const out: { start: number; text: string; fg: unknown; bg?: string }[] = []
      row.forEach((cell, c) => {
        const prev = out[out.length - 1]
        if (prev && prev.fg === cell.fg && prev.bg === cell.bg) prev.text += cell.text
        else out.push({ start: c, text: cell.text, fg: cell.fg, bg: cell.bg })
      })
      return out
    })
  })

  return (
    <Show when={route()?.type === "home" && visible() && !slashOpen()}>
      <box
        position="absolute"
        top={Math.floor(dimensions().height / 2) - 5}
        left={left()}
        width={COVER_WIDTH}
        height={4}
        backgroundColor={background}
      >
        <For each={runs()}>
          {(row, i) => (
            <For each={row}>
              {(run) => (
                <text
                  position="absolute"
                  top={i() + 1}
                  left={PAD + run.start}
                  width={run.text.length}
                  wrapMode="none"
                  fg={run.fg}
                  bg={run.bg}
                  selectable={false}
                >
                  {run.text}
                </text>
              )}
            </For>
          )}
        </For>
      </box>
    </Show>
  )
}

export default Plugin.define({
  id: "ava.brand",
  setup(context) {
    return context.ui.slot({ append: "app", render: () => <LogoOverlay context={context} /> })
  },
})
