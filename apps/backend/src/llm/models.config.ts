// Entity: IDD
// Relationship: Defines the provider and model option transport used by the IDD-backed Card editor.
export type Provider = "openai" | "openrouter" | "nous";

export type ConfiguredModelOption = {
  provider: Provider;
  key: string;
  label: string;
  providerModelId: string;
  default: boolean;
};
