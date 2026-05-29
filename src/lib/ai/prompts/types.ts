export interface PromptTemplate<TVars = void> {
  id: string;
  version: string;
  model: string;
  render: TVars extends void ? () => string : (vars: TVars) => string;
}
