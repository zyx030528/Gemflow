#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Profile 加载器：读 profiles/*.yaml 成 Profile 对象。"""
import glob
import os

PROFILES_DIR = os.path.dirname(os.path.abspath(__file__))


class Profile:
    """薄封装：属性访问 p.name / p.get(...)，底层是 dict。"""

    def __init__(self, data):
        self.data = data
        self.name = data["name"]
        self.path = data.get("_path", None)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def medium(self, key, default=None):
        """读嵌套在 `medium:` 下的字段（seal_exchange/uptake/peptide_pathway 等）。"""
        med = self.data.get("medium") or {}
        return med.get(key, default)

    def __getitem__(self, key):
        return self.data[key]

    def __contains__(self, key):
        return key in self.data

    def as_dict(self):
        return dict(self.data)


def _load_yaml(path):
    try:
        import yaml
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "需要 PyYAML 才能读 profile（%s）。请 `pip install pyyaml`。" % path
        ) from e
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def list_profiles():
    """列出所有可用 profile 名。"""
    names = []
    for p in sorted(glob.glob(os.path.join(PROFILES_DIR, "*.yaml"))):
        names.append(os.path.splitext(os.path.basename(p))[0])
    return names


def load_profile(name_or_path):
    """按名字（如 'peptide_fermenter'）或路径加载 profile。"""
    if os.path.sep in name_or_path or name_or_path.endswith(".yaml"):
        path = name_or_path
        if not os.path.isabs(path):
            path = os.path.join(PROFILES_DIR, path)
    else:
        path = os.path.join(PROFILES_DIR, name_or_path + ".yaml")

    if not os.path.exists(path):
        raise ValueError(
            "找不到 profile %r。可用：%s" % (name_or_path, ", ".join(list_profiles()))
        )
    data = _load_yaml(path)
    data["_path"] = path
    return Profile(data)
