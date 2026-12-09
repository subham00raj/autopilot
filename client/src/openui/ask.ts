/**
 * How a chooser in a reply reaches the tray above the composer.
 *
 * OpenUIBlock provides this; AskUser (overrides.ts) reads it. The tray itself
 * is passed in as a component so this file, and the library that imports it,
 * stay free of JSX and CSS for Node.
 */
import { createContext, type ComponentType } from "react";

export interface AskTrayProps {
  /** The question at the top of the tray; empty for a generic heading. */
  question: string;
  options: string[];
  /** Tick several options, then Continue; otherwise a click answers. */
  multiple: boolean;
  /** Showing: the reply is the latest one, complete and not yet answered. */
  open: boolean;
  onAnswer(text: string): void;
  onDismiss(): void;
}

export interface AskState {
  open: boolean;
  answer(text: string): void;
  dismiss(): void;
  Tray: ComponentType<AskTrayProps>;
}

export const AskContext = createContext<AskState | null>(null);
