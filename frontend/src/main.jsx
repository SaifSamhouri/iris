import { useState, useEffect, useRef } from "react"
import ReactDOM from "react-dom/client"
import Orb from "./Orb"

// Colors that mirror the Orb's STATE_CONFIG palette exactly
const STATE_COLORS = {
  idle:       { primary: "#1a4aaa", accent: "#2255cc", glow: "#0d2255", label: "STANDBY" },
  listening:  { primary: "#00cccc", accent: "#00ffff", glow: "#007777", label: "LISTENING" },
  thinking:   { primary: "#aaccee", accent: "#eef8ff", glow: "#aad4f4", label: "PROCESSING" },
  responding: { primary: "#2277ff", accent: "#44aaff", glow: "#0044cc", label: "RESPONDING" },
  alert:      { primary: "#ff4422", accent: "#ff8866", glow: "#aa0000", label: "ALERT" },
}

function useClock() {
  const [now, setNow] = useState(new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(id)
  }, [])
  return now
}

// JARVIS-style corner bracket decoration for panels
function Brackets({ color }) {
  const SIZE = 13
  const B = `1px solid ${color}`
  const base = { position: "absolute", width: SIZE, height: SIZE }
  return (
    <>
      <div style={{ ...base, top: 0, left: 0,  borderTop: B, borderLeft: B }} />
      <div style={{ ...base, top: 0, right: 0, borderTop: B, borderRight: B }} />
      <div style={{ ...base, bottom: 0, left: 0,  borderBottom: B, borderLeft: B }} />
      <div style={{ ...base, bottom: 0, right: 0, borderBottom: B, borderRight: B }} />
    </>
  )
}

function Panel({ children, color, style = {} }) {
  return (
    <div style={{ position: "relative", padding: "10px 14px", ...style }}>
      <Brackets color={color} />
      {children}
    </div>
  )
}

// Thin horizontal rule with diamond accent
function Divider({ color }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 5, margin: "5px 0" }}>
      <div style={{ flex: 1, height: 1, background: color, opacity: 0.3 }} />
      <div style={{ width: 3, height: 3, background: color, opacity: 0.5, transform: "rotate(45deg)" }} />
      <div style={{ flex: 1, height: 1, background: color, opacity: 0.3 }} />
    </div>
  )
}

function App() {
  const [irisState, setIrisState] = useState("idle")
  const [transcript, setTranscript] = useState("")
  const [connected, setConnected] = useState(false)
  const [blinkOn, setBlinkOn] = useState(true)
  const [micMuted, setMicMuted] = useState(false)
  const [voiceMuted, setVoiceMuted] = useState(false)
  const wsRef = useRef(null)
  const retryRef = useRef(null)
  const mountedRef = useRef(true)
  const now = useClock()

  // Blinking cursor for active states
  useEffect(() => {
    const id = setInterval(() => setBlinkOn(b => !b), 650)
    return () => clearInterval(id)
  }, [])

  const cfg = STATE_COLORS[irisState] || STATE_COLORS.idle
  const isProcessing = irisState === "listening" || irisState === "thinking"

  // WebSocket connection with auto-reconnect
  useEffect(() => {
    mountedRef.current = true
    function connect() {
      if (!mountedRef.current) return
      if (wsRef.current) { wsRef.current.onclose = null; wsRef.current.close() }
      const ws = new WebSocket("ws://localhost:8000/ws")
      wsRef.current = ws
      ws.onopen = () => {
        if (!mountedRef.current) return
        setConnected(true)
        if (retryRef.current) { clearTimeout(retryRef.current); retryRef.current = null }
      }
      ws.onmessage = (event) => {
        if (!mountedRef.current) return
        try {
          const data = JSON.parse(event.data)
          if (data.type === "status") setIrisState(data.state)
          if (data.type === "transcript") setTranscript(data.text)
          if (data.type === "mute") {
            setMicMuted(data.mic)
            setVoiceMuted(data.voice)
          }
        } catch {}
      }
      ws.onerror = () => {}
      ws.onclose = () => {
        if (!mountedRef.current) return
        setConnected(false)
        retryRef.current = setTimeout(connect, 1000)
      }
    }
    retryRef.current = setTimeout(connect, 1500)
    return () => {
      mountedRef.current = false
      if (retryRef.current) clearTimeout(retryRef.current)
      if (wsRef.current) { wsRef.current.onclose = null; wsRef.current.close() }
    }
  }, [])

  const toggleMic = () => fetch("http://localhost:8000/mute/mic", { method: "POST" }).catch(() => {})
  const toggleVoice = () => fetch("http://localhost:8000/mute/voice", { method: "POST" }).catch(() => {})

  const timeStr = now.toLocaleTimeString("en-US", { hour12: false })
  const dateStr = now.toLocaleDateString("en-US", {
    weekday: "long", month: "short", day: "numeric"
  }).toUpperCase()

  return (
    <div style={{
      width: "100vw",
      height: "100vh",
      background: "#000",
      position: "relative",
      overflow: "hidden",
      fontFamily: "'Courier New', monospace",
    }}>
      {/* Subtle scanline texture */}
      <div style={{
        position: "absolute", inset: 0, zIndex: 1, pointerEvents: "none",
        background: "repeating-linear-gradient(0deg, transparent, transparent 2px, rgba(0,0,0,0.022) 2px, rgba(0,0,0,0.022) 4px)",
      }} />

      {/* 3D Orb — full canvas, behind all HUD elements */}
      <div style={{ position: "absolute", inset: 0, zIndex: 0 }}>
        <Orb state={irisState} />
      </div>

      {/* ── TOP LEFT: IRIS identity ── */}
      <div style={{ position: "absolute", top: 24, left: 28, zIndex: 5 }}>
        <Panel color={cfg.primary} style={{ minWidth: 148 }}>
          <div style={{
            fontSize: 8.5, letterSpacing: "0.38em",
            color: cfg.primary, opacity: 0.55,
          }}>
            SYSTEM
          </div>
          <div style={{
            fontSize: 24, fontWeight: "bold", letterSpacing: "0.28em",
            color: cfg.accent, marginTop: 1,
            textShadow: `0 0 18px ${cfg.glow}`,
            transition: "color 1.2s ease, text-shadow 1.2s ease",
          }}>
            IRIS
          </div>
          <Divider color={cfg.primary} />
          <div style={{
            fontSize: 7.5, letterSpacing: "0.22em",
            color: cfg.primary, opacity: 0.42,
          }}>
            PERSONAL AI OS
          </div>
        </Panel>
      </div>

      {/* ── TOP RIGHT: Clock ── */}
      <div style={{ position: "absolute", top: 24, right: 28, zIndex: 5 }}>
        <Panel color={cfg.primary} style={{ textAlign: "right" }}>
          <div style={{
            fontSize: 24, letterSpacing: "0.06em", fontWeight: "bold",
            color: cfg.accent,
            textShadow: `0 0 18px ${cfg.glow}`,
            transition: "color 1.2s ease, text-shadow 1.2s ease",
          }}>
            {timeStr}
          </div>
          <Divider color={cfg.primary} />
          <div style={{
            fontSize: 7.5, letterSpacing: "0.22em",
            color: cfg.primary, opacity: 0.55,
          }}>
            {dateStr}
          </div>
        </Panel>
      </div>

      {/* ── CENTER: State label (floats just below orb center) ── */}
      <div style={{
        position: "absolute",
        top: "58%",
        left: 0, right: 0,
        textAlign: "center",
        zIndex: 5,
        pointerEvents: "none",
      }}>
        <span style={{
          fontSize: 9.5,
          letterSpacing: "0.6em",
          color: cfg.accent,
          textShadow: `0 0 22px ${cfg.accent}, 0 0 40px ${cfg.glow}`,
          transition: "color 1.2s ease, text-shadow 1.2s ease",
        }}>
          {cfg.label}
          <span style={{ opacity: isProcessing && blinkOn ? 1 : 0, transition: "opacity 0.1s" }}>
            _
          </span>
        </span>
      </div>

      {/* ── BOTTOM LEFT: Diagnostics ── */}
      <div style={{ position: "absolute", bottom: 26, left: 28, zIndex: 5 }}>
        <Panel color={cfg.primary} style={{ minWidth: 178 }}>
          <div style={{
            fontSize: 7.5, letterSpacing: "0.38em",
            color: cfg.primary, opacity: 0.5, marginBottom: 8,
          }}>
            DIAGNOSTICS
          </div>
          {[
            { k: "CORE",    v: "NOMINAL",                       ok: true  },
            { k: "VOICE",   v: "ACTIVE",                        ok: true  },
            { k: "MEMORY",  v: "ONLINE",                        ok: true  },
            { k: "LINK",    v: connected ? "LINKED" : "OFFLINE", ok: connected },
          ].map(({ k, v, ok }, i) => (
            <div key={k}>
              <div style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: 24,
              }}>
                <span style={{
                  fontSize: 7.5, letterSpacing: "0.18em",
                  color: cfg.primary, opacity: 0.5,
                }}>
                  {k}
                </span>
                <span style={{
                  fontSize: 7.5, letterSpacing: "0.18em",
                  color: ok ? cfg.accent : "#ff3333",
                  transition: "color 1.2s ease",
                }}>
                  {v}
                </span>
              </div>
              {i < 3 && <Divider color={cfg.primary} />}
            </div>
          ))}
        </Panel>
      </div>

      {/* ── BOTTOM RIGHT: Last response transcript ── */}
      <div style={{ position: "absolute", bottom: 26, right: 28, zIndex: 5, maxWidth: 265 }}>
        <Panel color={cfg.primary}>
          <div style={{
            fontSize: 7.5, letterSpacing: "0.38em",
            color: cfg.primary, opacity: 0.5, marginBottom: 8,
          }}>
            LAST RESPONSE
          </div>
          <div style={{
            fontSize: 10.5, lineHeight: 1.6,
            color: cfg.accent, opacity: 0.88,
            minHeight: 42,
            transition: "color 1.2s ease",
          }}>
            {transcript || "—"}
          </div>
        </Panel>
      </div>

      {/* ── BOTTOM CENTER: Mute controls ── */}
      <div style={{
        position: "absolute", bottom: 110, left: 0, right: 0,
        display: "flex", justifyContent: "center", gap: 16, zIndex: 10,
      }}>
        {[
          { label: "MIC",   muted: micMuted,   onClick: toggleMic,   muteLabel: "MIC MUTED"   },
          { label: "VOICE", muted: voiceMuted, onClick: toggleVoice, muteLabel: "VOICE MUTED" },
        ].map(({ label, muted, onClick, muteLabel }) => (
          <button
            key={label}
            onClick={onClick}
            style={{
              background: muted ? "rgba(255,51,51,0.08)" : "rgba(0,0,0,0.4)",
              border: `1px solid ${muted ? "#ff3333" : cfg.accent}`,
              color: muted ? "#ff3333" : cfg.accent,
              fontFamily: "'Courier New', monospace",
              fontSize: 9,
              letterSpacing: "0.3em",
              padding: "8px 20px",
              cursor: "pointer",
              textShadow: muted ? "0 0 12px #ff3333" : `0 0 8px ${cfg.glow}`,
              boxShadow: muted ? "0 0 12px rgba(255,51,51,0.25)" : "none",
              transition: "all 0.25s ease",
              outline: "none",
            }}
          >
            {muted ? muteLabel : label}
          </button>
        ))}
      </div>

      {/* ── Connection dot (top-right corner) ── */}
      <div style={{
        position: "absolute", top: 13, right: 13, zIndex: 20,
        width: 5, height: 5, borderRadius: "50%",
        background: connected ? "#00ff88" : "#ff3333",
        boxShadow: connected ? "0 0 8px #00ff88" : "0 0 8px #ff3333",
        transition: "all 0.5s",
      }} />
    </div>
  )
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />)
