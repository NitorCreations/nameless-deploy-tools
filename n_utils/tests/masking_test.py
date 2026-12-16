#!/usr/bin/env python

# Copyright 2026 Nitor Creations Oy
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import os
import stat
import subprocess
import sys

from collections import OrderedDict

import pytest

from n_utils import aws_infra_util, cf_deploy, cli, masking

INCLUDES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "includes")
SECRET = "s3cr3t-value"
PEM = "-----BEGIN KEY-----\nabc\n-----END KEY-----\n"


@pytest.fixture(autouse=True)
def clean_secrets(mocker, monkeypatch):
    mocker.patch.object(masking, "_secrets", set())
    mocker.patch.dict(aws_infra_util.ssm_params, clear=True)
    mocker.patch.dict(aws_infra_util.vault_params, clear=True)
    monkeypatch.delenv(masking.SECRET_PARAMS_VAR, raising=False)


def ssm_parameter(mocker, value, param_type):
    ssm = mocker.patch("n_utils.aws_infra_util.ssm")
    ssm.return_value.get_parameter.return_value = {"Parameter": {"Value": value, "Type": param_type}}


def test_mask_text():
    masking.register_secret(SECRET)
    masking.register_secret(SECRET + "-longer")
    assert masking.mask_text(f"a {SECRET}-longer b {SECRET}") == "a *** b ***"


def test_short_secret_is_only_masked_as_whole_value():
    masking.register_secret("y")
    assert masking.mask_data({"a": "y", "key": "yes"}) == {"a": "***", "key": "yes"}


def test_empty_values_are_ignored():
    for value in (None, "", " \n", b""):
        masking.register_secret(value)
    assert masking.mask_text("a b") == "a b"


def test_mask_data_keeps_original_and_order():
    masking.register_secret(SECRET.encode())
    data = OrderedDict([("b", [SECRET, 1]), ("a", {"c": f"x{SECRET}"})])
    masked = masking.mask_data(data)
    assert isinstance(masked, OrderedDict)
    assert list(masked.items()) == [("b", ["***", 1]), ("a", {"c": "x***"})]
    assert data["b"][0] == SECRET


def test_vault_and_secure_ssm_values_are_registered(mocker):
    mocker.patch("n_utils.aws_infra_util.Vault").return_value.lookup.return_value = "from-vault"
    ssm_parameter(mocker, "from-ssm", "SecureString")
    assert aws_infra_util._resolve_vault_parameter("a") == "from-vault"
    assert aws_infra_util._resolve_ssm_parameter("b") == "from-ssm"
    assert masking.mask_text("from-vault from-ssm") == "*** ***"


def test_plain_ssm_value_is_not_masked(mocker):
    ssm_parameter(mocker, "ami-12345", "String")
    aws_infra_util._resolve_ssm_parameter("ami")
    assert masking.mask_text("ami-12345") == "ami-12345"


def test_encrypt_does_not_print_plaintext(mocker, capfd):
    mocker.patch("n_utils.aws_infra_util.Vault").return_value.direct_encrypt.return_value = b"cipher"
    encrypted = aws_infra_util._process_value("Encrypt: {value: " + SECRET + "}", {})
    assert encrypted == "Y2lwaGVy"
    assert capfd.readouterr().out == ""
    assert masking.mask_text(SECRET) == "***"


def test_log_data_masks_multiline_secret(capfd):
    masking.register_secret(PEM)
    cf_deploy.log_data({"Key": PEM, "Other": "visible"}, output_format="json")
    out = capfd.readouterr().out
    assert "BEGIN KEY" not in out
    assert "visible" in out


def test_deploy_masks_secrets_and_noecho_parameters(mocker, monkeypatch, capfd, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("AWS_DEFAULT_REGION", "REGION"):
        monkeypatch.setenv(name, "eu-west-1")
    monkeypatch.setenv("paramResolved", SECRET)
    monkeypatch.setenv("paramHidden", "custom-hidden")
    monkeypatch.setenv(masking.SECRET_PARAMS_VAR, "paramResolved")
    template = OrderedDict(
        Parameters=OrderedDict(
            paramResolved={"Type": "String"},
            paramHidden={"Type": "String", "NoEcho": True},
            paramHiddenDefault={"Type": "String", "NoEcho": "true", "Default": "default-hidden"},
            paramVisible={"Type": "String", "Default": "visible"},
        ),
        Resources={"A": {"Properties": {"Url": f"https://u:{SECRET}@host"}}},
    )
    mocker.patch("n_utils.cf_deploy.REDIRECTED", True)
    mocker.patch("n_utils.cf_deploy.aws_infra_util.yaml_to_dict", return_value=template)
    mocker.patch("n_utils.cf_deploy.resolve_ami", return_value=(None, None, None))
    create = mocker.patch("n_utils.cf_deploy.create_or_update_stack", return_value="CREATE_COMPLETE")
    cf_deploy.deploy("stack", "template.yaml", "eu-west-1")
    out = capfd.readouterr().out
    for hidden in (SECRET, "custom-hidden", "default-hidden"):
        assert hidden not in out
    assert "visible" in out
    # The real values must still be deployed
    assert SECRET in create.call_args[0][1]
    assert {"ParameterKey": "paramHidden", "ParameterValue": "custom-hidden"} in create.call_args[0][2]


def test_load_parameters_exports_names_of_secrets(mocker, monkeypatch, capsys):
    def load(**_):
        masking.register_secret(SECRET)
        return {"paramA": SECRET, "paramUrl": f"x:{SECRET}", "paramB": "visible"}

    mocker.patch("n_utils.cli.load_parameters", side_effect=load)
    monkeypatch.setattr(sys, "argv", ["load-parameters", "-e"])
    cli.cli_load_parameters()
    out = capsys.readouterr().out
    assert "NDT_SECRET_PARAMS='paramA,paramUrl'" in out
    # Output is for consumption by the caller, not a log
    assert f"paramA='{SECRET}'" in out


SCRIPTS = [
    "bake-docker.sh",
    "deploy-azure.sh",
    "deploy-cdk.sh",
    "deploy-serverless.sh",
    "deploy-stack.sh",
    "deploy-terraform.sh",
    "terraform-pull-state.sh",
    "undeploy-azure.sh",
    "undeploy-cdk.sh",
    "undeploy-serverless.sh",
    "undeploy-stack.sh",
    "undeploy-terraform.sh",
]

NDT_STUB = """#!/bin/bash
case "$1" in
  load-parameters)
    case " $* " in *" -e "*) ;; *) exit 0;; esac
    cat << EOF
paramSecret='s3cr3t-value' DEPLOY_ROLE_ARN=role DEPLOY_AZURE_SUBSCRIPTION=sub REGION=eu-west-1 STACK_NAME=s
AZURE_LOCATION=loc AZURE_SCOPE=group DOCKER_NAME=d BUILD_NUMBER=1 TF_BACKEND_CONF=none SKIP_NPM=y
ORIG_STACK_NAME=sub ORIG_CDK_NAME=sub ORIG_SERVERLESS_NAME=sub ORIG_TERRAFORM_NAME=sub ORIG_AZURE_NAME=sub
ORIG_DOCKER_NAME=sub
export paramSecret
EOF
    ;;
  assume-role | session-to-env | profile-to-env)
    echo "AWS_ACCESS_KEY_ID=id AWS_SECRET_ACCESS_KEY=s3cr3t-value-key AWS_SESSION_TOKEN=s3cr3t-value-token"
    echo "export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN"
    ;;
  ecr-ensure-repo)
    echo "REPO=repo"
    echo "docker login -u AWS -p s3cr3t-value-ecr host"
    ;;
esac
"""


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_trace_does_not_contain_secrets(script, tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name in ("ndt", "docker", "terraform", "npx", "npm", "aws", "az", "cf-update-stack"):
        stub = stubs / name
        stub.write_text(NDT_STUB if name == "ndt" else "#!/bin/bash\nexit 0\n")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    for kind in ("stack", "docker", "cdk", "serverless", "terraform", "azure"):
        directory = tmp_path / "comp" / f"{kind}-sub"
        directory.mkdir(parents=True)
        (directory / "template.yaml").write_text("{}")
    result = subprocess.run(
        ["bash", os.path.join(INCLUDES, script), "comp", "sub"],
        cwd=tmp_path,
        env={"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(tmp_path)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
    )
    output = result.stdout + result.stderr
    assert "set -x" not in output
    assert "AWS_SESSION_TOKEN=" not in output
    assert SECRET not in output
    # Tracing continues after the secrets have been read. This script discards its trace.
    if script != "terraform-pull-state.sh":
        assert "\n+ " in output
    assert result.returncode == 0, output[-2000:]
