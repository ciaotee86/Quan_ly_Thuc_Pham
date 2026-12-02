export * from './domain/calendar-date';
export * from './domain/food-entities';
export * from './domain/pantry-formatters';
export * from './domain/protocol-contracts';

export * from './data/sql-seed-dataset';
export * from './data/ai-scan-presets';

export * from './engine/fefo-recommender';
export * from './engine/alerts-calculator';
export * from './engine/inventory-ledger';
export * from './engine/analytics-aggregator';

export * from './protocol/simulated-server-node';
export * from './protocol/client-transport';
export {
  compressImageFileToBase64,
  getNativeBridgeWindow,
  hasNativeBridge,
  isLivePythonServerOrigin,
  isServerAppRole,
  pythonApiRequest,
  requestAiRecipeSuggestions,
  waitForNativeBridgeReady,
  type AiRecipeSuggestionResponse,
  type AiSuggestedRecipe,
  type AndroidTcpBridge,
  type PyWebViewTcpApi,
  type PythonPacketTracePayload,
  type PythonStatusPayload,
} from './protocol/python-live-bridge';
