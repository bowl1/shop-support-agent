"""Deploy the current policies, tool contracts and resolution schema to Foundry."""
import hashlib
from pathlib import Path
from .chat_agent import NAME, INSTRUCTIONS, Resolution, project_client
from .chat_tools import SPECS
from .config import ROOT, load_settings


def write_env(updates):
    path = ROOT / '.env'
    lines = path.read_text().splitlines() if path.exists() else []
    lines = [line for line in lines if line.split('=', 1)[0].strip() not in updates]
    path.write_text('\n'.join(lines + [f'{key}={value}' for key, value in updates.items()]) + '\n')


def setup():
    from azure.ai.projects.models import (
        FileSearchTool, FunctionTool, PromptAgentDefinition,
        PromptAgentDefinitionTextOptions, TextResponseFormatJsonSchema,
    )
    settings = load_settings()
    paths = sorted((ROOT / 'data' / 'policies').glob('*.md'))
    if len(paths) != 3:
        raise RuntimeError('Expected the three current policy documents')
    digest = hashlib.sha256(b''.join(p.name.encode() + p.read_bytes() for p in paths)).hexdigest()
    with project_client(settings) as project:
        client = project.get_openai_client()
        store = next((v for v in client.vector_stores.list(limit=100)
                      if v.name == 'hygge-playground-policies-v1.2'
                      and (v.metadata or {}).get('policy_digest') == digest
                      and getattr(v.file_counts, 'completed', 0) == len(paths)), None)
        if store is None:
            store = client.vector_stores.create(name='hygge-playground-policies-v1.2',
                                                metadata={'policy_digest': digest})
            files = [p.open('rb') for p in paths]
            try:
                batch = client.vector_stores.file_batches.upload_and_poll(vector_store_id=store.id, files=files)
                if batch.status != 'completed' or batch.file_counts.failed:
                    raise RuntimeError('Policy upload did not complete successfully')
            finally:
                for file in files:
                    file.close()
        specs = [FileSearchTool(vector_store_ids=[store.id], max_num_results=4)]
        for name, (description, args, _) in SPECS.items():
            specs.append(FunctionTool(name=name, description=description,
                                      parameters=args.model_json_schema(), strict=False))
        agent = project.agents.create_version(agent_name=NAME,
            description='Customer support: read-only tools and validated return requests',
            metadata={'policy_digest': digest, 'design_version': '1.2'},
            definition=PromptAgentDefinition(model=settings.model_deployment,
                instructions=INSTRUCTIONS, tools=specs,
                text=PromptAgentDefinitionTextOptions(format=TextResponseFormatJsonSchema(
                    name='resolution', schema=Resolution.model_json_schema(), strict=True))))
        write_env({'FOUNDRY_AGENT_VERSION': str(agent.version), 'FOUNDRY_VECTOR_STORE_ID': store.id})
        print(f'Deployed {agent.name} version {agent.version}; policies: {store.id}')
        return agent.version


if __name__ == '__main__':
    setup()
