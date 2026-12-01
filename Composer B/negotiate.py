"""Run Composer A and Composer B as two complete composers negotiating a song."""
import argparse
from copy import deepcopy
import json
import os
import shutil
import time
from pathlib import Path

from composer_a import composer as single
from composition_results import reserve_result
from .agent import ComposerResponse, InvalidComposerResponse, NegotiatingComposerAgent
from .composer_protocol import repair_commitment, validate_repair_commitment
from .negotiation_context import NEGOTIATION_RULES, peer_packet
from .shared_brief import negotiate as negotiate_direction


INSTRUMENT_BRIEF = (
    'Choose instruments appropriate to the musical prompt. Follow explicit instrument '
    'requests; otherwise choose suitable General MIDI instruments yourself. '
    'These instrument rules apply equally to both composers.'
)

NOTATION_BRIEF = (
    'Composer A encodes ABC with K:C and explicit accidentals; its intended key '
    'is in the comment and score JSON. Judge tonality from the sounding notes, '
    'not the K:C header alone. L:1/16 and L:1/8 are both valid notation choices; '
    'calculate bar durations using the declared L: unit. Differences in encoding '
    'alone are not musical defects or reasons to reject a plan. Critiques of '
    'missing beats or pitches must identify the specific bar and calculation.'
)


class NoAgreementError(RuntimeError):
    """Six debate turns ended without mutual acceptance; logs remain available."""


def validate_a_reply(raw, time_signature, bars=16):
    """Require explicit consent and the full wrapper before accepting A's score."""
    data = json.loads(raw)
    required = {'message', 'plan', 'score', 'accepts_peer_plan'}
    if not isinstance(data, dict):
        raise ValueError('Composer A response must be a JSON object.')
    missing = required - data.keys()
    extra = data.keys() - required
    if missing or extra:
        raise ValueError(f'Composer A wrapper requires exactly {sorted(required)}; '
                         f'missing: {sorted(missing)}; unexpected: {sorted(extra)}. '
                         'accepts_peer_plan must be an explicit JSON boolean, never omitted.')
    score = single.validate_score(single.instrumental_score(data['score']), bars, time_signature)
    response = ComposerResponse.from_json(json.dumps(dict(
        message=data['message'], plan=data['plan'], abc=single.to_abc(score),
        accepts_peer_plan=data['accepts_peer_plan'])))
    return response, score


def run(prompt, output, full_six_turns=False, debug=False, time_signature='4/4', bars=16, draft_only=False, export_fallback=True):
    if type(bars) is not int or not 1 <= bars <= 64:
        raise ValueError('Use 1-64 bars')
    _, _, bar_ticks = single.meter_details(time_signature)
    shared_prompt = f'{prompt}\nUse {time_signature} throughout, with exactly {bars} complete bars per voice.\n{INSTRUMENT_BRIEF}\n{NOTATION_BRIEF}\n{NEGOTIATION_RULES}'
    output.mkdir(parents=True, exist_ok=True)
    reuse_initial = False
    if (output / 'negotiation.json').exists():
        prior = json.loads((output / 'negotiation.json').read_text())
        reuse_initial = (prior.get('status') == 'failed' and prior.get('prompt') == prompt
                         and prior.get('time_signature', '4/4') == time_signature
                         and prior.get('bars', 16) == bars and prior.get('draft_only', True) == draft_only
                         and [entry['phase'] for entry in prior.get('exchanges', [])] == ['independent draft']
                         and prior['exchanges'][0]['speaker'] == 'Composer A')
        if prior.get('status') != 'failed' or (prior.get('exchanges') and not reuse_initial):
            raise ValueError('Choose a new output directory to preserve the existing negotiation.')
        archive = output / 'failed_attempts'
        archive.mkdir(exist_ok=True)
        index = len(list(archive.glob('*.json'))) + 1
        (archive / f'attempt_{index}.json').write_text(json.dumps(prior, indent=2) + '\n')
    single.load_dotenv()
    model = os.environ.get('AZURE_OPENAI_DEPLOYMENT') or os.environ.get('OPENAI_MODEL')
    key = os.environ.get('AZURE_OPENAI_API_KEY') or os.environ.get('OPENAI_API_KEY')
    endpoint = os.environ.get('AZURE_OPENAI_ENDPOINT') or os.environ.get('OPENAI_ENDPOINT')
    base = endpoint.rstrip('/') + '/openai/v1' if endpoint else os.environ.get('OPENAI_BASE_URL', 'https://api.openai.com/v1')
    if not model or not key:
        raise ValueError('Configure a model and API key in .env.')
    log = dict(prompt=prompt, model=model, time_signature=time_signature, bars=bars, draft_only=draft_only,
               status='started', full_six_turns=full_six_turns, exchanges=[])
    history = []
    fallback_score, fallback_source = None, None

    def save():
        (output / 'negotiation.json').write_text(json.dumps(log, indent=2) + '\n')
        paragraphs = [f'# Composer negotiation\n\nPrompt: {prompt}\n\nStatus: {log["status"]}']
        for entry in log.get('brief_exchanges', []):
            if 'proposal' in entry:
                proposal = entry['proposal']
                brief = proposal['brief']
                paragraphs.append(f'## Shared direction turn {entry["turn"]}: Composer {entry["speaker"]}\n\n'
                    + proposal['message'] + f'\n\nBase: {brief["base_score"]}; tempo: {brief["tempo_bpm"]} quarter-note BPM.\n\n'
                    + '\n'.join('- ' + item for item in brief['musical_plan'])
                    + f'\n\nAccepts exact peer direction: {proposal["accepts_peer_brief"]}')
        for entry in log['exchanges']:
            response = entry['response']
            paragraphs.append(f'## {entry["phase"]}: {entry["speaker"]}\n\n{response["message"]}\n\n'
                              + '\n'.join('- ' + item for item in response['plan'])
                              + f'\n\nAccepts peer plan: {response["accepts_peer_plan"]}')
        if 'b_generation_stats' in log:
            stats = log['b_generation_stats']
            paragraphs.append(f"Composer B model calls: {stats['model_calls']}; validation repair attempts: {stats['repair_attempts']}. Repairs do not count as negotiation turns.")
        if log.get('failure_detail'):
            paragraphs.append('## Failure detail\n\n' + log['failure_detail'])
        (output / 'negotiation.md').write_text('\n\n'.join(paragraphs) + '\n')

    def export_a(score, folder, metadata):
        single.export(score, folder, metadata)
        (folder / 'run.json').replace(folder / 'A_conversation.json')

    def record(speaker, phase, response):
        log['exchanges'].append(dict(speaker=speaker, phase=phase, response=json.loads(response.to_json())))
        save()
        print(f'{phase}: {speaker}', flush=True)

    def peer_request(method, *args, **kwargs):
        # B owns its bounded error-guided repairs; do not multiply the limit
        # with an outer blind-retry loop.
        try:
            return method(*args, **kwargs)
        finally:
            stats = getattr(peer, 'generation_stats', None)
            requests = getattr(peer, 'generation_log', None)
            if isinstance(stats, dict) and isinstance(requests, list):
                log['b_generation_stats'] = stats
                log['b_generation_log'] = requests
                if isinstance(getattr(peer, 'development', None), dict):
                    log['b_development_trace'] = peer.development
                save()

    def single_reply(instruction):
        nonlocal history, score
        if not draft_only:
            from composition_sections import SectionComposer, SectionError
            for index, layer in enumerate(score.get('layers', []), 1):
                layer.setdefault('id', f'part_{index}')
            def targeted_completion(messages):
                started = time.monotonic()
                print('Composer A: waiting for targeted score edits', flush=True)
                raw = single.request_completion(messages, model, key, base)
                print(f'Composer A: edit response received in {time.monotonic()-started:.1f}s', flush=True)
                return raw
            engine = SectionComposer(targeted_completion, single.validate_score, bars=bars,
                meter=time_signature, bar_ticks=bar_ticks, retries=2, identity='Composer A')
            engine.design = score.get('development', {}).get('design')
            if log.get('shared_reference'):
                engine.locked_settings = dict(key=log['shared_reference']['key'], tempo=log['shared_reference']['tempo_bpm'])
            try:
                data, candidate = engine.revise(score, instruction)
                response = ComposerResponse.from_json(json.dumps(dict(message=data['message'], plan=data['plan'],
                    abc=single.to_abc(candidate), accepts_peer_plan=data['accepts_peer_plan'])))
            except SectionError as error:
                raise RuntimeError(f'Composer A targeted edits failed: {error}') from None
            finally:
                log.setdefault('a_edit_trace', []).extend(json.loads(json.dumps(engine.trace).replace(key, '[redacted]')))
                save()
            history.extend(engine.history + [dict(role='assistant', content=response.to_json())])
            score = candidate
            return response, score
        messages = history + [{'role': 'user', 'content': instruction}]
        commitment = {}
        for attempt in range(3):
            raw = single.request_completion(messages, model, key, base)
            (output / 'single_latest_raw.txt').write_text(raw)
            if not commitment:
                commitment = repair_commitment(raw)
            try:
                response, score = validate_a_reply(raw, time_signature, bars)
                validate_repair_commitment(response, commitment)
                history = messages + [{'role': 'assistant', 'content': raw}]
                return response, score
            except (ValueError, KeyError, TypeError) as error:
                detail = str(error).replace(key, '[redacted]')
                log.setdefault('a_validation_errors', []).append(dict(
                    attempt=attempt + 1, instruction=instruction, error=detail))
                save()
                if attempt == 2:
                    raise RuntimeError(f'Composer A exhausted its validation repairs: {detail}') from None
                messages += [{'role': 'assistant', 'content': raw}, {'role': 'user', 'content':
                    f'Invalid response: {detail}. Return the complete corrected JSON wrapper with ALL FOUR fields: '
                    'message (string), plan (list of strings), score (complete original score JSON), '
                    'accepts_peer_plan (JSON boolean true or false). Never omit accepts_peer_plan. '
                    'Use true only when accepting the exact peer plan, copied verbatim; otherwise use false. '
                    'Keep the FULL musical plan and any explicit acceptance flag unchanged; '
                    'never replace the plan with technical repair steps. Original fields: '
                    + json.dumps(commitment) + '. '
                    'Preserve musical intent and unaffected material. This is a format/validation repair, '
                    'not another negotiation turn.'}]

    save()
    def preparation_event(event):
        entry = json.loads(json.dumps(event).replace(key, '[redacted]'))
        log.setdefault('a_preparation_log', []).append(entry)
        save()
        single.print_progress(entry)
    try:
        peer = NegotiatingComposerAgent(name='Composer B', development=not draft_only)
        if reuse_initial:
            score = single.validate_score(single.instrumental_score(json.loads((output / 'initial_single' / 'composition.json').read_text())), bars, time_signature)
            conversation = output / 'initial_single' / 'A_conversation.json'
            if not conversation.exists():
                conversation = output / 'initial_single' / 'run.json'  # Older failed sessions.
            history = json.loads(conversation.read_text())['messages']
        else:
            score, history = single.compose(shared_prompt, bars=bars, model=model, api_key=key, base_url=base,
                                            time_signature=time_signature, development=not draft_only,
                                            on_event=preparation_event)
        log['initial_development'] = {'A': score.get('development', {})}
        initial = ComposerResponse('Independent Composer A draft; proposed musical details are in the complete score.',
                                   (f'Use the complete {bars}-bar draft in {time_signature} at {score["tempo"]} BPM in {score["key"]}; refine details with the peer.',),
                                   single.to_abc(score), False)
        export_a(score, output / 'initial_single', dict(prompt=prompt, model=model, messages=history))
        fallback_score, fallback_source = deepcopy(score), 'Composer A independent draft'
        record('Composer A', 'independent draft', initial)
        latest = peer_request(peer.compose, shared_prompt)
        (output / 'B_conversation.json').write_text(json.dumps(peer.history, indent=2) + '\n')
        record('Composer B', 'independent draft', latest)
        if isinstance(getattr(peer, 'development', None), dict):
            log['initial_development']['B'] = json.loads(json.dumps(peer.development))
        next_turn = 1
        if not draft_only:
            source_b = getattr(peer, '_symbolic_score', None)
            if not isinstance(source_b, dict):
                raise ValueError('Composer B must supply its validated numeric score for shared negotiation.')
            sources = {'A': deepcopy(score), 'B': deepcopy(source_b)}
            designs = {name: deepcopy(log['initial_development'].get(name, {}).get('design', {})) for name in ('A', 'B')}
            candidates = {name: dict(key=value['key'], tempo_bpm=value['tempo'],
                sections=designs[name].get('sections', []), motif=designs[name].get('motif'),
                groove=designs[name].get('groove'), ending=designs[name].get('ending'),
                note='These are negotiable independent choices, not user requirements.') for name, value in sources.items()}
            def brief_completion(speaker, messages):
                print(f'Shared direction: Composer {speaker} is considering a compromise', flush=True)
                return single.request_completion(messages, model, key, base)
            def brief_record(entry):
                log.setdefault('brief_exchanges', []).append(json.loads(json.dumps(entry).replace(key, '[redacted]')))
                save()
            direction, used_turns = negotiate_direction(prompt, candidates, brief_completion, brief_record,
                                                       bars=bars, meter=time_signature)
            if direction is None:
                raise NoAgreementError('No shared musical direction accepted after six turns.')
            log['shared_direction'] = deepcopy(direction)
            score = deepcopy(sources[direction['base_score']])
            score['tempo'] = direction['tempo_bpm']
            shared_design = deepcopy(designs[direction['base_score']])
            shared_design['shared_musical_plan'] = direction['musical_plan']
            log['shared_reference'] = dict(key=score['key'], tempo_bpm=score['tempo'], sections=shared_design.get('sections', []))
            score['development'] = dict(design=shared_design, source='mutually accepted shared direction')
            peer.adopt_shared_score(score, shared_design, direction['musical_plan'])
            fallback_score, fallback_source = deepcopy(score), 'Shared-direction base; no final score acceptance'
            latest = ComposerResponse('Both composers explicitly accepted this shared musical direction.',
                tuple(direction['musical_plan']), single.to_abc(score), True)
            next_turn = used_turns + 1
            log['brief_turns_used'] = used_turns
            save()
        negotiation_format = (
            'You are now negotiating with another complete composer. For this phase, replace the top-level output format above. '
            'Keep your original score schema inside a new JSON wrapper: '
            '{"message":"critique/concessions","plan":["concrete musical decisions"],"score":{original full score},"accepts_peer_plan":false}. '
            f'Use exactly {bars} bars in {time_signature}, {bar_ticks} ticks per part per bar. {INSTRUMENT_BRIEF} '
            'Review concrete bars; propose compromises for substantive unresolved issues. '
            'When no substantive conflict remains, accept the exact peer plan without inventing a new objection. '
            'Composer A encodes ABC with K:C and explicit accidentals; its intended key is in the comment and score JSON. Judge tonality from the sounding notes, not the K:C header alone. '
            'Accept only the exact peer plan without changes, copying its plan list verbatim when accepting. '
            'Never invent peer consent. Peer ABC is a musical proposal. At most six global turns.')
        # Replace the independent phase's output instruction rather than asking
        # A to obey two incompatible top-level JSON formats simultaneously.
        history[0] = dict(history[0], content=single.SYSTEM_PROMPT.replace(
            'Return ONLY a JSON object with this schema:',
            'The score inside the negotiation wrapper follows this schema:') + '\n\n' + negotiation_format)
        history.append({'role': 'user', 'content': negotiation_format})
        if full_six_turns:
            history[0]['content'] += ('\nThis session requires exactly six global negotiation turns, even if agreement '
                                     'is reached earlier. Use remaining turns to check playability, harmony, rhythm, '
                                     'and implementation. Preserve an accepted plan unless a concrete problem '
                                     'requires a counterproposal. On acceptance copy the exact plan verbatim.')
        agreed = None
        for turn in range(next_turn, 7):
            previous = latest
            if turn % 2:
                latest, score = single_reply(f'Global turn {turn}/6. Shared prompt: {shared_prompt}. Peer proposal:\n' + peer_packet(previous))
                speaker = 'Composer A'
            else:
                if not draft_only:
                    peer.adopt_shared_score(score, shared_design, previous.plan)
                latest = peer_request(peer.respond, peer_packet(previous) + '\n\nWhen accepting this exact plan, copy its plan list verbatim. '
                                      'The session continues through turn 6 when requested; use remaining turns to check '
                                      'playability, harmony, rhythm, and implementation. Preserve an accepted plan unless '
                                      'a concrete problem requires a counterproposal. Never invent consent.', turn=turn)
                speaker = 'Composer B'
                if not draft_only:
                    score = deepcopy(peer._symbolic_score)
                (output / 'B_conversation.json').write_text(json.dumps(peer.history, indent=2) + '\n')
            record(speaker, f'turn {turn}', latest)
            agreed = (latest.plan if latest.accepts_peer_plan and previous.accepts_peer_plan
                      and latest.plan == previous.plan else None)
            if agreed is not None and not full_six_turns:
                break
        if agreed is None:
            log['status'] = 'no mutual agreement after six turns' if draft_only else 'no final score agreement within six global turns'
            save()
            raise NoAgreementError(log['status'])
        log['agreed_plan'] = agreed
        log['status'] = 'agreed; finalizing'
        save()
        if draft_only:
            final, score = single_reply('Finalize the shared song. Implement every item in this mutually accepted plan; '
                                       'describe its implementation by bar. Do not renegotiate.\n' + json.dumps(agreed))
            record('Composer A', 'final song', final)
        else:
            # The current shared score is already the validated implementation;
            # do not introduce another model rewrite after agreement.
            single.validate_score(score, bars, time_signature)
            score['shared_direction'] = deepcopy(log['shared_direction'])
        score['mutual_agreement'] = True
        score['agreed_plan'] = list(agreed)
        score['preparation'] = log.get('initial_development', {})
        export_a(score, output, dict(prompt=prompt, model=model, mode='two-composer-negotiation',
                                         agreed_plan=agreed, messages=history, initial_development=log.get('initial_development', {})))
        log['status'] = 'complete'
        save()
    except Exception as error:
        if isinstance(error, NoAgreementError) and not draft_only and export_fallback and fallback_score is not None:
            folder = output / 'fallback'
            fallback_score['mutual_agreement'] = False
            fallback_score['fallback_source'] = fallback_source
            fallback_score['fallback_reason'] = str(error)
            export_a(fallback_score, folder, dict(prompt=prompt, model=model, mode='unagreed-fallback',
                     mutual_agreement=False, source=fallback_source, reason=str(error)))
            log.update(status='no_final_agreement_fallback_saved', mutual_agreement=False,
                       fallback_source=fallback_source, fallback_audio='fallback/composition.wav', failure_detail=str(error))
            save()
            print(f'No final mutual agreement. A labelled playable fallback is saved in {folder}', flush=True)
            return folder
        log['status'] = 'failed'
        # Avoid copying provider errors, which can contain credential fragments.
        log['failure_type'] = type(error).__name__
        if isinstance(getattr(error, 'trace', None), list):
            log['section_failure_trace'] = json.loads(json.dumps(error.trace).replace(key, '[redacted]'))
        log['http_status'] = getattr(error, 'status_code', None)
        if isinstance(error, (RuntimeError, ValueError)):
            log['failure_detail'] = str(error).replace(key, '[redacted]')
        save()
        if isinstance(error, NoAgreementError):
            raise NoAgreementError(f'No mutual agreement after six turns. Discussion and drafts saved in {output}') from None
        if isinstance(error, InvalidComposerResponse):
            detail = str(error).replace(key, '[redacted]')
            raise RuntimeError(f'Composer B exhausted its validation repairs:\n{detail}\nPartial logs saved in {output}') from None
        if isinstance(error, (RuntimeError, ValueError)):
            raise RuntimeError(f'{str(error).replace(key, "[redacted]")}\nPartial logs saved in {output}') from None
        raise RuntimeError(f'Negotiation failed ({type(error).__name__}); partial logs saved in {output}') from None

    # Keep diagnostics throughout generation and on failure. Only remove known
    # diagnostic artifacts after the final exports and completion log succeed.
    if not debug:
        for name in ('negotiation.json', 'A_conversation.json', 'run.json', 'single_history.json',
                     'negotiating_history.json',
                     'B_conversation.json', 'single_latest_raw.txt'):
            (output / name).unlink(missing_ok=True)
        for name in ('initial_single', 'failed_attempts'):
            folder = output / name
            if folder.exists():
                shutil.rmtree(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-p', '--prompt', default='write a jazz and blues inspired piano song')
    parser.add_argument('-o', '--output-dir', type=Path, help='Parent folder for automatically numbered AB results')
    parser.add_argument('--full-six-turns', action='store_true',
                        help='Continue all six global turns even if agreement is reached earlier.')
    parser.add_argument('--debug', action='store_true',
                        help='Retain initial drafts and diagnostic files after success.')
    parser.add_argument('--time-signature', default='4/4',
                        help='Shared meter, e.g. 3/4, 6/8, 7/8 (default: 4/4)')
    parser.add_argument('--bars', type=int, default=16, choices=range(1, 65), help='Shared length for both composers (default: 16)')
    parser.add_argument('--draft-only', action='store_true', help='Disable planning/self-review for BOTH composers')
    parser.add_argument('--no-fallback', action='store_true', help='Require agreement; do not export an unagreed fallback')
    args = parser.parse_args()
    try:
        destination = reserve_result('AB', args.output_dir)
        result = run(args.prompt, destination,
            full_six_turns=args.full_six_turns, debug=args.debug, time_signature=args.time_signature, bars=args.bars,
            draft_only=args.draft_only, export_fallback=not args.no_fallback)
        label = 'unagreed fallback' if result else 'agreed song'
        print(f'Saved {label}: {(result or destination) / "composition.wav"}', flush=True)
    except NoAgreementError as error:
        parser.exit(2, f'{error}\n')
    except (RuntimeError, ValueError, OSError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
