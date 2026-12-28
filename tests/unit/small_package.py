"""A package with a small model, trained by the code of the training on made-up rows."""

import json
from importlib import import_module
from pathlib import Path

import yaml
from training_data import synthetic_transactions

from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.registry.package import PackageOrigin, describe, digest_of
from fraud_platform.registry.policy import DecisionPolicy
from fraud_platform.registry.reference import reference_score
from fraud_platform.training.dataset import Examples
from fraud_platform.training.models import calibrate, fit_model

POLICY = DecisionPolicy(review=0.05, decline=0.3)


def write_small_package(
    folder: Path, policy: DecisionPolicy = POLICY, wrong_by: float = 0.0
) -> str:
    """Gives back the digest. `wrong_by` moves the score that the service will expect."""
    transactions = synthetic_transactions()
    inputs = build_model_inputs(transactions)
    examples = Examples(
        features=inputs,
        labels=transactions["is_fraud"].to_numpy(),
        amounts=transactions["amt"].to_numpy(),
        card_ids=transactions["card_id"].to_numpy(),
        times=transactions["trans_date_trans_time"],
    )
    parameters = {"n_estimators": 10, "max_depth": 3, "n_jobs": 1}
    fitted = fit_model("xgboost", parameters, 1, examples.part(slice(0, 900)))
    model = calibrate(fitted, examples.part(slice(900, 1200)))
    files = folder / "model"
    files.mkdir(parents=True)
    skops = import_module("skops.io")
    skops.dump(model, files / "model.skops")
    # As MLflow writes them.
    kinds = {"float64": "double", "int64": "long", "int32": "integer", "str": "string"}
    columns = [{"name": name, "type": kinds[str(kind)]} for name, kind in inputs.dtypes.items()]
    description = {
        "signature": {"inputs": json.dumps(columns)},
        "flavors": {
            "sklearn": {
                "pickled_model": "model.skops",
                "serialization_format": "skops",
                "skops_trusted_types": skops.get_untrusted_types(file=files / "model.skops"),
            }
        },
    }
    (files / "MLmodel").write_text(yaml.safe_dump(description), encoding="utf-8")
    digest = digest_of(files)
    origin = PackageOrigin(
        model_name="fraud-model",
        model_version=7,
        digest=digest,
        run_id="a" * 32,
        git_commit="c" * 40,
    )
    text = describe(origin, policy, reference_score(model) + wrong_by)
    (folder / "package.json").write_text(text, encoding="utf-8", newline="\n")
    return digest
