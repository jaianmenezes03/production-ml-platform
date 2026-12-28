"""The trees of the model in ONNX Runtime, to compare them with XGBoost. The service has no ONNX."""

import json
import math
from importlib import import_module
from typing import Any

import numpy as np

from fraud_platform.registry.package import ModelPackage
from fraud_platform.serving.prediction import NativeXGBoost, special

ROW, MARGIN = "row", "margin"


def to_onnx(raw: bytes) -> bytes:
    """From the JSON of XGBoost. The usual converter adds the base score after the trees.

    XGBoost starts from it, and in 32 bits another order gives another sum, which changed the
    decision of two validation rows. So here it is a first tree with only one leaf.
    """
    learner = json.loads(raw)["learner"]
    if learner["objective"]["name"] != "binary:logistic":
        raise ValueError("Only a binary:logistic model is converted")
    base = float(np.float32(learner["learner_model_param"]["base_score"].strip("[]")))
    trees = learner["gradient_booster"]["model"]["trees"]
    if any(any(tree["split_type"]) for tree in trees):
        raise ValueError("Splits by category are not converted")
    leaf: dict[str, Any] = {
        "left_children": [-1],
        "right_children": [-1],
        "split_indices": [0],
        "split_conditions": [math.log(base / (1 - base))],
        "default_left": [0],
    }
    nodes: dict[str, list[Any]] = {
        name: []
        for name in (
            *("nodes_treeids", "nodes_nodeids", "nodes_featureids", "nodes_modes", "nodes_values"),
            *("nodes_truenodeids", "nodes_falsenodeids", "nodes_missing_value_tracks_true"),
            *("target_treeids", "target_nodeids", "target_ids", "target_weights"),
        )
    }
    for number, tree in enumerate([leaf, *trees]):
        for node, left in enumerate(tree["left_children"]):
            is_leaf = left == -1
            value = tree["split_conditions"][node]
            nodes["nodes_treeids"].append(number)
            nodes["nodes_nodeids"].append(node)
            nodes["nodes_featureids"].append(tree["split_indices"][node])
            nodes["nodes_modes"].append("LEAF" if is_leaf else "BRANCH_LT")
            nodes["nodes_values"].append(0.0 if is_leaf else value)
            nodes["nodes_truenodeids"].append(0 if is_leaf else left)
            nodes["nodes_falsenodeids"].append(0 if is_leaf else tree["right_children"][node])
            nodes["nodes_missing_value_tracks_true"].append(int(tree["default_left"][node]))
            if is_leaf:
                nodes["target_treeids"].append(number)
                nodes["target_nodeids"].append(node)
                nodes["target_ids"].append(0)
                nodes["target_weights"].append(value)
    helper, kinds = import_module("onnx.helper"), import_module("onnx").TensorProto
    trees_node = helper.make_node(
        "TreeEnsembleRegressor",
        [ROW],
        [MARGIN],
        domain="ai.onnx.ml",
        n_targets=1,
        post_transform="NONE",
        **nodes,
    )
    width = int(learner["learner_model_param"]["num_feature"])
    graph = helper.make_graph(
        [trees_node],
        "trees",
        [helper.make_tensor_value_info(ROW, kinds.FLOAT, [None, width])],
        [helper.make_tensor_value_info(MARGIN, kinds.FLOAT, [None, 1])],
    )
    versions = [helper.make_opsetid("", 15), helper.make_opsetid("ai.onnx.ml", 3)]
    content: bytes = helper.make_model(
        graph, opset_imports=versions, ir_version=8
    ).SerializeToString()
    return content


class OnnxTrees(NativeXGBoost):
    """The same preparation and calibration as the service, with other trees between them."""

    def __init__(self, package: ModelPackage, threads: int = 1) -> None:
        super().__init__(package, threads)
        runtime = import_module("onnxruntime")
        options = runtime.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1
        # Threads that wait by spinning would use CPU without doing any work.
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._session = runtime.InferenceSession(
            to_onnx(bytes(self.trees.save_raw("json"))), options, providers=["CPUExecutionProvider"]
        )

    def uncalibrated(self, row: np.ndarray) -> np.ndarray:
        # A value too large for 32 bits becomes infinity, as inside XGBoost.
        with np.errstate(over="ignore"):
            small = row.astype(np.float32)
        margin = self._session.run([MARGIN], {ROW: small})[0][:, 0]
        found: np.ndarray = special.expit(margin)
        return found
