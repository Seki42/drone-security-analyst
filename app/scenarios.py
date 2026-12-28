from pathlib import Path

from app.models import Scenario


def load_scenarios(directory: Path) -> dict[str, Scenario]:
    scenarios = {}
    for path in sorted(directory.glob('*.json')):
        scenario = Scenario.model_validate_json(path.read_text(encoding='utf-8'))
        if not scenario.frames or scenario.scenario_id != path.stem or scenario.scenario_id == 'custom':
            raise ValueError(f'Invalid scenario identifier or empty fixture in {path.name}.')
        scenarios[scenario.scenario_id] = scenario
    if not scenarios:
        raise ValueError('No synthetic scenario fixtures found.')

    scenarios['custom'] = Scenario(
        scenario_id='custom',
        title='Custom synthetic frames',
        description='Start an empty run and submit synthetic captions and telemetry.',
        property_timezone='Asia/Kolkata',
        source='operator_synthetic_text_frames',
        frames=[],
    )
    return scenarios


def scenario_metadata(scenario: Scenario) -> dict:
    return {
        **scenario.model_dump(exclude={'frames'}),
        'frame_count': len(scenario.frames),
        'start': scenario.frames[0].timestamp.isoformat() if scenario.frames else None,
        'end': scenario.frames[-1].timestamp.isoformat() if scenario.frames else None,
    }
