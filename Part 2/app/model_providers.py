"""Provider adapters: credentials and model configuration stay on the server."""
import importlib.util
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import quote

PROVIDERS = {'codex': 'OpenAI / Codex', 'openrouter': 'OpenRouter', 'claude': 'Claude', 'bedrock': 'AWS Bedrock'}

class ProviderError(Exception):
    """A safe, user-facing configuration or provider error."""


def _required(name):
    value = os.getenv(name, '').strip()
    if not value:
        raise ProviderError(f'Set {name} in the server environment for this provider.')
    return value


def _request(url, headers, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json', **headers})
    try:
        with urllib.request.urlopen(req, timeout=45) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError('The selected provider could not complete the request. Check its configuration and access.') from exc


def _text(blocks):
    return ''.join(block.get('text', '') for block in blocks if block.get('type') in ('text', 'output_text'))


def model_json(provider, instruction, data):
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise ProviderError('Select a supported model provider.')
    user_text = json.dumps(data)
    try:
        if provider == 'codex':
            key = _required('OPENAI_API_KEY')
            model = _required('OPENAI_MODEL')
            response = _request('https://api.openai.com/v1/responses', {'Authorization': 'Bearer ' + key},
                {'model': model, 'instructions': instruction, 'input': user_text,
                 'text': {'format': {'type': 'json_object'}}})
            content = ''.join(_text(item.get('content', [])) for item in response['output'] if item.get('type') == 'message')
        elif provider == 'openrouter':
            key = _required('OPENROUTER_API_KEY'); model = _required('OPENROUTER_MODEL')
            response = _request('https://openrouter.ai/api/v1/chat/completions', {'Authorization': 'Bearer ' + key},
                {'model': model, 'messages': [{'role':'system','content':instruction}, {'role':'user','content':user_text}], 'response_format': {'type':'json_object'}})
            content = response['choices'][0]['message']['content']
        elif provider == 'claude':
            key = _required('ANTHROPIC_API_KEY'); model = _required('ANTHROPIC_MODEL')
            response = _request('https://api.anthropic.com/v1/messages', {'x-api-key':key, 'anthropic-version':'2023-06-01'},
                {'model':model, 'max_tokens':1024, 'system':instruction, 'messages':[{'role':'user','content':user_text}]})
            content = _text(response['content'])
        else:
            model = _required('BEDROCK_MODEL_ID')
            region = os.getenv('AWS_REGION') or os.getenv('AWS_DEFAULT_REGION')
            if not region:
                raise ProviderError('Set AWS_REGION or AWS_DEFAULT_REGION for AWS Bedrock.')
            if not re.fullmatch(r'[a-z]{2}(?:-gov)?-[a-z]+-\d', region):
                raise ProviderError('The AWS region format is invalid.')
            token = os.getenv('AWS_BEARER_TOKEN_BEDROCK', '').strip()
            if token:
                url = f'https://bedrock-runtime.{region}.amazonaws.com/model/{quote(model, safe="")}/converse'
                response = _request(url, {'Authorization': 'Bearer ' + token},
                    {'system':[{'text':instruction}], 'messages':[{'role':'user','content':[{'text':user_text}]}], 'inferenceConfig':{'maxTokens':1024}})
            else:
                if importlib.util.find_spec('boto3') is None:
                    raise ProviderError('Install boto3 to use AWS credentials, or set AWS_BEARER_TOKEN_BEDROCK for a Bedrock API key.')
                import boto3
                from botocore.config import Config
                try:
                    client = boto3.client('bedrock-runtime', region_name=region, config=Config(connect_timeout=10, read_timeout=45, retries={'total_max_attempts': 2}))
                    response = client.converse(modelId=model, system=[{'text':instruction}],
                        messages=[{'role':'user','content':[{'text':user_text}]}], inferenceConfig={'maxTokens':1024})
                except Exception as exc:
                    raise ProviderError('AWS Bedrock could not complete the request. Check credentials, region, model access and configuration.') from exc
            content = ''.join(block.get('text', '') for block in response['output']['message']['content'])
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError('Expected a JSON object')
        return parsed
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ProviderError('The selected model did not return a usable JSON response. Try again or select another model.') from exc
