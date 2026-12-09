import { AnimatePresence, motion } from "motion/react";
import { ChevronDown, Clock, Wrench } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { prettyJson, prettyToolName } from "../turns";
import type { Activity, Step } from "../types";

interface Props {
  activity: Activity[];
  /** Still working: the header shimmers and the timer runs. */
  active: boolean;
  startedAt?: number;
  thinkMs?: number;
}

function duration(ms: number): string {
  const s = Math.max(1, Math.round(ms / 1000));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

/** Shown, rotating, while the model works with nothing specific to report yet. */
const SPINNER_VERBS = [
  "Accomplishing", "Actioning", "Actualizing", "Architecting", "Baking", "Beaming", "Beboppin'", "Befuddling",
  "Billowing", "Blanching", "Bloviating", "Boogieing", "Boondoggling", "Booping", "Bootstrapping", "Brewing",
  "Burrowing", "Calculating", "Canoodling", "Caramelizing", "Cascading", "Catapulting", "Cerebrating", "Channeling",
  "Channelling", "Choreographing", "Churning", "Clauding", "Coalescing", "Cogitating", "Combobulating", "Composing",
  "Computing", "Concocting", "Considering", "Contemplating", "Cooking", "Crafting", "Creating", "Crunching", "Crystallizing",
  "Cultivating", "Deciphering", "Deliberating", "Determining", "Dilly-dallying", "Discombobulating", "Doing", "Doodling",
  "Drizzling", "Ebbing", "Effecting", "Elucidating", "Embellishing", "Enchanting", "Envisioning", "Evaporating", "Fermenting",
  "Fiddle-faddling", "Finagling", "Flambeing", "Flibbertigibbeting", "Flowing", "Flummoxing", "Fluttering",
  "Forging", "Forming", "Frolicking", "Frosting", "Gallivanting", "Galloping", "Garnishing", "Generating",
  "Germinating", "Gitifying", "Grooving", "Gusting", "Harmonizing", "Hashing", "Hatching", "Herding",
  "Honking", "Hullaballooing", "Hyperspacing", "Ideating", "Imagining", "Improvising", "Incubating",
  "Inferring", "Infusing", "Ionizing", "Jitterbugging", "Julienning", "Kneading", "Leavening", "Levitating",
  "Lollygagging", "Manifesting", "Marinating", "Meandering", "Metamorphosing", "Misting", "Moonwalking",
  "Moseying", "Mulling", "Mustering", "Musing", "Nebulizing", "Nesting", "Newspapering", "Noodling",
  "Nucleating", "Orbiting", "Orchestrating", "Osmosing", "Perambulating", "Percolating", "Perusing",
  "Philosophising", "Photosynthesizing", "Pollinating", "Pondering", "Pontificating", "Pouncing",
  "Precipitating", "Prestidigitating", "Processing", "Proofing", "Propagating", "Puttering", "Puzzling",
  "Quantumizing", "Razzle-dazzling", "Razzmatazzing", "Recombobulating", "Reticulating", "Roosting",
  "Ruminating", "Sauteing", "Scampering", "Schlepping", "Scurrying", "Seasoning", "Shenaniganing",
  "Shimmying", "Simmering", "Skedaddling", "Sketching", "Slithering", "Smooshing", "Sock-hopping",
  "Spelunking", "Spinning", "Sprouting", "Stewing", "Sublimating", "Swirling", "Swooping", "Symbioting",
  "Synthesizing", "Tempering", "Thinking", "Thundering", "Tinkering", "Tomfoolering", "Topsy-turvying",
  "Transfiguring", "Transmuting", "Twisting", "Undulating", "Unfurling", "Unravelling"
];

/** How long each spinner verb stays up. */
const VERB_MS = 2800;

/** Spinner glyph frames, played forwards then backwards. */
const FRAMES = ["·", "✢", "✳", "✶", "✻", "✽", "✻", "✶", "✳", "✢"];

/** What the assistant is doing right now, or null before it has said
 *  anything (a spinner verb is shown then). Verbs only fill the wait before
 *  the first thought. */
function headline(activity: Activity[], active: boolean): string | null {
  const last = activity.at(-1);
  if (!last) return active ? null : "Thinking";
  if (active) {
    if (activity.some((a) => a.kind === "tool" && a.step.approval?.state === "pending")) {
      return "Waiting for your approval";
    }
    const retrying = activity.findLast((a) => a.kind === "tool" && a.step.retry && !a.step.done);
    if (retrying?.kind === "tool") {
      return `${prettyToolName(retrying.step.name)} didn't respond, trying again`;
    }
    if (last.kind === "thought") return last.text;
    if (!last.step.done) return `Using ${prettyToolName(last.step.name)}`;
    // A finished tool: the model is reading its result. Once it has started
    // thinking, keep its latest thought up rather than going back to verbs.
    const thought = activity.findLast((a) => a.kind === "thought");
    return thought?.kind === "thought" ? thought.text : null;
  }
  const thought = activity.findLast((a) => a.kind === "thought");
  if (thought?.kind === "thought") return thought.text;
  const tools = activity.filter((a) => a.kind === "tool");
  const first = tools[0]?.kind === "tool" ? prettyToolName(tools[0].step.name) : "tools";
  return tools.length > 1 ? `Used ${first} and ${tools.length - 1} more` : `Used ${first}`;
}

const sentence = (text: string) => text.trim().replace(/[.…]*$/, ".");

/** A spinner verb that changes every few seconds, starting at a random one. */
function useSpinnerVerb(running: boolean): string {
  const [index, setIndex] = useState(() => Math.floor(Math.random() * SPINNER_VERBS.length));
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      // Jump ahead by a random step so the order doesn't feel scripted.
      setIndex((i) => (i + 1 + Math.floor(Math.random() * (SPINNER_VERBS.length - 1))) % SPINNER_VERBS.length);
    }, VERB_MS);
    return () => clearInterval(timer);
  }, [running]);
  return SPINNER_VERBS[index];
}

/** The animated glyph beside the working line. */
function Spinner() {
  const [frame, setFrame] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setFrame((f) => (f + 1) % FRAMES.length), 120);
    return () => clearInterval(timer);
  }, []);
  return (
    <span className="act-spinner" aria-hidden="true">
      {FRAMES[frame]}
    </span>
  );
}

/**
 * What the assistant did before answering: one quiet line that expands into
 * a timeline of its thoughts and tool calls.
 */
export default function ActivityBlock({ activity, active, startedAt, thinkMs }: Props) {
  const [open, setOpen] = useState(false);
  const [, tick] = useState(0);

  // Re-render each second so the live timer moves.
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [active]);

  const specific = headline(activity, active);
  const verb = useSpinnerVerb(active && specific === null);
  // Finished: the summary ("Used …" or the last thought). Working: what's
  // happening, or a spinner verb while there is nothing to say yet.
  const title = active ? null : (specific ?? "Thinking");
  const canOpen = activity.length > 0;
  const elapsed = thinkMs ?? (startedAt ? Date.now() - startedAt : undefined);

  return (
    <div className="act">
      <button
        className="act-head"
        onClick={() => canOpen && setOpen((o) => !o)}
        aria-expanded={canOpen ? open : undefined}
        disabled={!canOpen}
      >
        {active ? (
          <span className="act-working">
            <Spinner />
            {/* The verb fills the wait only until there is something real to
                say; a thought or tool replaces it at once. */}
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={specific ?? verb}
                className={`${specific ? "act-status" : "act-verb"} shimmer-text`}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.15 }}
              >
                {specific ?? `${verb}…`}
              </motion.span>
            </AnimatePresence>
          </span>
        ) : (
          <span className="act-title">{title}</span>
        )}
        {canOpen && (
          <motion.span className="act-chevron" animate={{ rotate: open ? 180 : 0 }}>
            <ChevronDown size={15} />
          </motion.span>
        )}
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            className="act-panel-wrap"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.25, ease: [0.2, 0.8, 0.2, 1] }}
          >
            <div className="act-panel">
              {elapsed !== undefined && (
                <div className="act-meta">
                  {active ? `Thinking for ${duration(elapsed)}` : `Thought for ${duration(elapsed)}`}
                </div>
              )}
              <ol className="act-list">
                {activity.map((item, i) =>
                  item.kind === "thought" ? (
                    <Row key={i} icon={<Clock size={13} />}>
                      <span className="act-text">{sentence(item.text)}</span>
                    </Row>
                  ) : (
                    <ToolRow key={item.step.id} step={item.step} />
                  ),
                )}
              </ol>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function Row({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <motion.li
      className="act-row"
      initial={{ opacity: 0, x: -6 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.2 }}
    >
      <span className="act-icon">{icon}</span>
      <div className="act-body">{children}</div>
    </motion.li>
  );
}

const APPROVAL_BADGES: Record<string, { label: string; ok: boolean }> = {
  approve: { label: "Allowed", ok: true },
  always: { label: "Always allowed", ok: true },
  deny: { label: "Denied", ok: false },
  timeout: { label: "Not answered", ok: false },
  cancelled: { label: "Cancelled", ok: false },
};

function ToolRow({ step }: { step: Step }) {
  const [open, setOpen] = useState(false);

  return (
    <Row icon={<Wrench size={13} />}>
      <button className="act-tool" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className={step.done ? "" : "shimmer-text"}>{prettyToolName(step.name)}</span>
        {step.failed && <span className="act-badge is-bad">Failed</span>}
        {!step.done && step.retry && (
          <span className="act-badge is-warn" title={step.retry.reason}>
            Retrying {step.retry.attempt + 1}/{step.retry.attempts}
          </span>
        )}
        {step.approval && APPROVAL_BADGES[step.approval.state] && (
          <span className={`act-badge ${APPROVAL_BADGES[step.approval.state].ok ? "is-ok" : "is-bad"}`}>
            {APPROVAL_BADGES[step.approval.state].label}
          </span>
        )}
        <motion.span className="act-chevron" animate={{ rotate: open ? 180 : 0 }}>
          <ChevronDown size={13} />
        </motion.span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            className="act-detail"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.22 }}
          >
            <div className="act-label">Input</div>
            <pre>{prettyJson(step.args) || "—"}</pre>
            <div className="act-label">Result</div>
            <pre>{step.result ?? (step.done ? "—" : "Waiting…")}</pre>
          </motion.div>
        )}
      </AnimatePresence>
    </Row>
  );
}
