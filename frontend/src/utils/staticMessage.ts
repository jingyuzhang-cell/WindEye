/** Static message holder — bridges antd App.useApp() context with non-component error handlers. */
import type { MessageInstance } from 'antd/es/message/interface';

let _message: MessageInstance | null = null;

export function setStaticMessage(api: MessageInstance) {
  _message = api;
}

export function getStaticMessage(): MessageInstance | null {
  return _message;
}

const message = {
  success: (content: string) => _message?.success(content),
  error: (content: string) => _message?.error(content),
  warning: (content: string) => _message?.warning(content),
  info: (content: string) => _message?.info(content),
  loading: (content: string) => _message?.loading(content),
  destroy: () => _message?.destroy(),
};

export default message;
