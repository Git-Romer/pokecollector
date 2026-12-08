"""Build runtime source bindings from the existing researched printing evidence.

Run from any directory: python backend/scripts/build_printing_treatment_bindings.py
This prepares local identity data only; it does not qualify or publish assets.
"""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def build_bindings():
    normalized = {row['candidateKey']: row['assets'] for row in json.loads(
        (ROOT / 'docs' / 'printing-treatment-normalized-assets.json').read_text())['entries']}
    bindings = []
    for filename in ['printing-treatment-evidence.json', 'reverse-printing-treatment-evidence.json']:
        evidence = json.loads((ROOT / 'docs' / filename).read_text())
        for identity in evidence['identities']:
            for source in identity.get('candidates', [identity]):
                value = source.get('proposed_printing_detail', identity.get('value'))
                roles = {'mask': 'mask.png'}
                if source['foil_profile'] == 'reverse':
                    roles['foilMap'] = 'foil-map.png'
                output = normalized[source['candidate_key']]
                if set(output) != set(roles) or any(
                    output[role]['sourceSha256'] != source['assets'][path]['sha256']
                    for role, path in roles.items()
                ):
                    raise ValueError('Normalization does not match the researched source')
                bindings.append({
                    'card_id': identity['card_id'], 'language': identity['language'],
                    'variant': identity['finish'], 'key': value.removeprefix('@holo/'),
                    'candidate_key': source['candidate_key'],
                    'base_image_sha256': source['base_sha256'],
                    'asset_sha256': {role: output[role]['sha256'] for role in roles},
                })
    keys = [(b['card_id'], b['language'], b['variant'], b['key']) for b in bindings]
    if len(keys) != len(set(keys)):
        raise ValueError('Duplicate exact printing binding')
    return sorted(bindings, key=lambda b: (b['card_id'], b['language'], b['variant'], b['key']))


if __name__ == '__main__':
    output = ROOT / 'backend' / 'services' / 'printing_treatment_bindings.json'
    output.write_text(json.dumps(build_bindings(), indent=2) + '\n')
    print(f'Prepared {len(build_bindings())} source bindings in {output.relative_to(ROOT)}; no publication.')
