import { ChatMessage, Subgraph, RiskReport, RiskStage, CommunityResult, RiskTransmissionResult, CommunityDiscoveryStandaloneResponse } from './api';

export interface WorkspaceState {
  graphData: Subgraph | null;
  riskReport: RiskReport | null;
  riskStages: RiskStage[];
  riskCommunity: CommunityResult | null;
  riskTransmission?: RiskTransmissionResult | null;
  communityDiscoveryData?: CommunityDiscoveryStandaloneResponse | null;
  activeRightPanel?: string;
}

export interface ChatSession {
  id: string;
  title: string;
  updatedAt: number;
  messages: ChatMessage[];
  workspaceState: WorkspaceState;
}
