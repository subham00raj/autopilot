import { motion } from "motion/react";

const SUGGESTIONS = ["Summarise an article", "Draft an email", "Plan my week", "Explain a concept"];

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 5) return "Still up?";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

const fade = {
  initial: { opacity: 0, y: 8 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, transition: { duration: 0.15 } },
};

export function Greeting() {
  return (
    <motion.h2 className="greeting" {...fade} transition={{ duration: 0.5, ease: [0.2, 0.8, 0.2, 1] }}>
      {greeting()}
    </motion.h2>
  );
}

export function Suggestions({ onPick }: { onPick(text: string): void }) {
  return (
    <motion.div className="suggestions" {...fade} transition={{ duration: 0.5, delay: 0.15 }}>
      {SUGGESTIONS.map((text) => (
        <button key={text} className="suggestion" onClick={() => onPick(text)}>
          {text}
        </button>
      ))}
    </motion.div>
  );
}
