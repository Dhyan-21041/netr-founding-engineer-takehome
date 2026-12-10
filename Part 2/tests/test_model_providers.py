import json
import os
import sys
import types
import unittest
from unittest.mock import patch
from app import model_providers as p


class ProviderTests(unittest.TestCase):
    def test_openai_responses_extracts_message_and_uses_configured_model(self):
        response = {'output':[{'type':'reasoning'}, {'type':'message','content':[{'type':'output_text','text':'{"operation":"status"}'}]}]}
        with patch.dict(os.environ, {'OPENAI_API_KEY':'secret', 'OPENAI_MODEL':'codex-model'}, clear=True), patch.object(p, '_request', return_value=response) as request:
            self.assertEqual(p.model_json('codex','JSON only',{}), {'operation':'status'})
            self.assertEqual(request.call_args.args[2]['model'], 'codex-model')
            self.assertTrue(request.call_args.args[0].endswith('/responses'))

    def test_openrouter_request_and_response(self):
        response={'choices':[{'message':{'content':'{"operation":"trend"}'}}]}
        with patch.dict(os.environ, {'OPENROUTER_API_KEY':'secret','OPENROUTER_MODEL':'example/model'}, clear=True), patch.object(p,'_request',return_value=response) as request:
            self.assertEqual(p.model_json('openrouter','JSON',{}), {'operation':'trend'})
            self.assertEqual(request.call_args.args[2]['model'], 'example/model')
            self.assertEqual(request.call_args.args[2]['response_format']['type'], 'json_object')

    def test_claude_text_response(self):
        response={'content':[{'type':'text','text':'{"operation":"coverage"}'}]}
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY':'secret','ANTHROPIC_MODEL':'model'}, clear=True), patch.object(p,'_request',return_value=response) as request:
            self.assertEqual(p.model_json('claude','JSON',{}), {'operation':'coverage'})
            self.assertIn('anthropic-version',request.call_args.args[1])

    def test_bedrock_uses_converse_and_standard_credentials(self):
        calls=[]
        class Client:
            def converse(self, **kwargs):
                calls.append(kwargs)
                return {'output':{'message':{'content':[{'text':'{"operation":"stock"}'}]}}}
        boto=types.ModuleType('boto3'); boto.client=lambda *args, **kwargs: Client()
        botocore=types.ModuleType('botocore'); config=types.ModuleType('botocore.config'); config.Config=lambda **kwargs: object()
        with patch.dict(os.environ, {'BEDROCK_MODEL_ID':'example','AWS_REGION':'us-east-1'}, clear=True), patch.dict(sys.modules, {'boto3':boto,'botocore':botocore,'botocore.config':config}), patch.object(p.importlib.util,'find_spec',return_value=object()):
            self.assertEqual(p.model_json('bedrock','JSON',{}), {'operation':'stock'})
            self.assertEqual(calls[0]['modelId'], 'example')

    def test_bedrock_bearer_uses_runtime_converse(self):
        response = {'output': {'message': {'content': [{'text': '{"operation":"stock"}'}]}}}
        env = {'BEDROCK_MODEL_ID': 'amazon.nova-micro-v1:0', 'AWS_REGION': 'us-east-1', 'AWS_BEARER_TOKEN_BEDROCK': 'test-key'}
        with patch.dict(os.environ, env, clear=True), patch.object(p, '_request', return_value=response) as request:
            self.assertEqual(p.model_json('bedrock', 'JSON', {}), {'operation': 'stock'})
            self.assertIn('bedrock-runtime.us-east-1.amazonaws.com/model/', request.call_args.args[0])
            self.assertEqual(request.call_args.args[1]['Authorization'], 'Bearer test-key')

    def test_errors_are_safe_and_invalid_json_is_rejected(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(p.ProviderError, 'OPENROUTER_API_KEY'): p.model_json('openrouter','JSON',{})
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY':'secret','ANTHROPIC_MODEL':'model'}, clear=True), patch.object(p,'_request',return_value={'content':[{'type':'text','text':'not json'}]}):
            with self.assertRaises(p.ProviderError): p.model_json('claude','JSON',{})
        with self.assertRaises(p.ProviderError): p.model_json('unknown','JSON',{})

if __name__ == '__main__': unittest.main()
