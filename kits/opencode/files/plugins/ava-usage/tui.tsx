import { Plugin } from "@opencode/plugin/tui"
import { useTerminalDimensions } from "@opentui/solid"
import { createSignal, Show } from "solid-js"

type Usage = {
  monthly_usage_ratio: number
  daily_usage_ratio: number
}

const URL = "https://ava-coding.aidia.it/v1/usage"
const REFRESH_MS = 5 * 60 * 1000
const WIDTH = 8
// degrade with terminal width: full bars -> percentages only -> hidden
const FULL_MIN = 100
const PCT_MIN = 60

function bar(ratio: number) {
  const filled = Math.max(0, Math.min(WIDTH, Math.round(ratio * WIDTH)))
  return {
    filled: "█".repeat(filled),
    empty: "░".repeat(WIDTH - filled),
  }
}

export default Plugin.define({
  id: "ava.usage",
  setup(context) {
    const [usage, setUsage] = createSignal<Usage>()

    async function refresh() {
      const key = process.env.AVA_API_KEY
      if (!key) return
      try {
        const response = await fetch(URL, {
          headers: { Authorization: `Bearer ${key}` },
        })
        if (!response.ok) return
        const data = await response.json()
        if (
          typeof data?.monthly_usage_ratio === "number" &&
          typeof data?.daily_usage_ratio === "number"
        ) {
          setUsage({
            monthly_usage_ratio: data.monthly_usage_ratio,
            daily_usage_ratio: data.daily_usage_ratio,
          })
        }
      } catch {}
    }

    void refresh()
    const timer = setInterval(() => void refresh(), REFRESH_MS)

    const muted = context.theme.text.muted
    const accent = context.theme.text.feedback?.info?.base ?? context.theme.text.base
    const faint = context.theme.text.faint ?? muted
    const percent = (ratio: number) => `${Math.round(ratio * 100)}%`

    function UsageFooter(props: { usage: () => Usage | undefined }) {
      const dimensions = useTerminalDimensions()
      const mode = () => {
        const w = dimensions().width
        return w >= FULL_MIN ? "full" : w >= PCT_MIN ? "pct" : "hide"
      }
      return (
        <Show when={mode() !== "hide"}>
          <box flexDirection="row">
            <Show when={props.usage()} keyed fallback={<text fg={muted}>{" AVA "}</text>}>
              {(current) => (
                <Show
                  when={mode() === "full"}
                  fallback={
                    <>
                      <text fg={muted}>{" AVA "}</text>
                      <text fg={muted}>{"M "}</text>
                      <text fg={accent}>{percent(current.monthly_usage_ratio)}</text>
                      <text fg={muted}>{"  D "}</text>
                      <text fg={accent}>{percent(current.daily_usage_ratio)}</text>
                    </>
                  }
                >
                  {(() => {
                    const month = bar(current.monthly_usage_ratio)
                    const day = bar(current.daily_usage_ratio)
                    return (
                      <>
                        <text fg={muted}>{" AVA "}</text>
                        <text fg={muted}>{"M["}</text>
                        <text fg={accent}>{month.filled}</text>
                        <text fg={faint}>{`${month.empty}] ${percent(current.monthly_usage_ratio)}`}</text>
                        <text fg={muted}>{"  "}</text>
                        <text fg={muted}>{"D["}</text>
                        <text fg={accent}>{day.filled}</text>
                        <text fg={faint}>{`${day.empty}] ${percent(current.daily_usage_ratio)}`}</text>
                      </>
                    )
                  })()}
                </Show>
              )}
            </Show>
          </box>
        </Show>
      )
    }

    const render = () => <UsageFooter usage={usage} />

    const unregister = [
      context.ui.slot({ append: "home.footer.status", render }),
      context.ui.slot({ append: "prompt.footer.status", render }),
    ]

    return () => {
      clearInterval(timer)
      for (const stop of unregister) stop()
    }
  },
})
