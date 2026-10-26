export type Block =
  | { type: 'text'; text: string }
  | {
      type: 'tool_call';
      call_id: string;
      name: string;
      arguments: Record<string, unknown>;
    }
  | {
      type: 'tool_result';
      call_id: string;
      content: string;
      is_error: boolean;
      truncated: boolean;
    }
  | { type: 'image'; attachment_id: string };
export type Message = {
  id: string;
  parent_id: string | null;
  role: 'user' | 'assistant' | 'tool' | 'system';
  content: Block[];
  created_at: string;
};
export type Approval = {
  call_id: string;
  name: string;
  arguments: Record<string, unknown>;
  preview: string;
};
export type Payload = {
  type: string;
  text?: string;
  message?: Message | string;
  provider?: string;
  model?: string;
  call_id?: string;
  name?: string;
  arguments?: Record<string, unknown>;
  preview?: string;
  call?: Extract<Block, { type: 'tool_call' }>;
  content?: string;
  is_error?: boolean;
  duration_ms?: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  status?: string;
};
export type Event = {
  event_id: string;
  sequence: number;
  run_id: string;
  timestamp: string;
  payload: Payload;
};
export type Session = { id: string; title: string; active_run: string | null };
export type Detail = {
  id: string;
  head_id: string | null;
  messages: Message[];
  branches: Message[];
  events: Event[];
  active_run: string | null;
  approvals: Approval[];
};
export type Config = {
  provider: 'openai';
  model: string;
  base_url: string;
  workspace: string;
  permissions: string;
  native_tools: boolean;
};
export const messageText = (message: Message) =>
  message.content
    .filter((b): b is Extract<Block, { type: 'text' }> => b.type === 'text')
    .map((b) => b.text)
    .join('');
