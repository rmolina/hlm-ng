# Releasing hlm-ng

The repository has one version for two Python distributions, one source
archive on Zenodo and an optional Clear Creek image. Branch pushes and
pull requests run [CI](.github/workflows/ci.yml). They do not publish.
The [release workflow](.github/workflows/release.yml) runs only for
published, stable GitHub releases of the public `rmolina/hlm-ng` repository
with the repository variable `RELEASE_ENABLED` set to `true`.

CI builds a Linux x86-64 wheel for `hlm-ng`, audits the native library
with `auditwheel` and runs the confluence example with
`HLM_NG_SOLVER=numba` in a clean environment. The `hlm-models` wheel
contains only Python code. Both packages also ship source archives.
Building `hlm-ng` from source requires a C++17 compiler.

## Before the first public release

1. Review [the data terms](examples/clear-creek/data/README.md#sources-and-changes)
   and third-party notices before making the repository public. The GitHub
   and Zenodo source archives include the examples. The wheels and Python
   source distributions contain only their respective packages and metadata.
2. Create the GitHub environments `pypi` and `pypi-models`. On PyPI, configure a
   [pending Trusted Publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
   for each new project, `hlm-ng` and `hlm-models`. For existing projects,
   configure the publisher in the project settings. PyPI distinguishes
   pending publishers using the environment when the repository and
   workflow are shared.

   | Field | Value |
   | --- | --- |
   | Owner | `rmolina` |
   | Repository | `hlm-ng` |
   | Workflow filename | `release.yml` |
   | Environment for `hlm-ng` | `pypi` |
   | Environment for `hlm-models` | `pypi-models` |

   Each publishing job uses a short-lived identity from GitHub Actions
   and downloads only its own wheel and source archive. The framework
   publishes first because the models depend on it.
   Leave PyPI passwords and API tokens out of GitHub.
3. After the repository is public, [enable it on Zenodo](https://help.zenodo.org/docs/vcs/enable-repository/)
   before publishing the first GitHub release. Zenodo reads
   [CITATION.cff](CITATION.cff) and archives releases independently of
   GitHub Actions. The workflow switches and test results do not control
   Zenodo. Review citation metadata and the archive contents in advance.
4. For Docker Hub, create the GitHub environment `dockerhub` and give it
   a secret named `DOCKERHUB_TOKEN` with push access for `rdmolina/hlm-ng`.
   Enable this job separately with the repository variable
   `DOCKERHUB_ENABLED=true`. It pushes only the tag matching the GitHub
   release, for example `rdmolina/hlm-ng:v0.1.0`. It leaves `latest` and `dev`
   untouched.
5. Restrict publishing environments to release tags and review access to
   create tags and releases. Enable `RELEASE_ENABLED=true` in the repository's
   Actions variables when the publishers are ready.

## Cut a release

1. Set the same stable version (for example `0.1.0`) in both package
   `pyproject.toml` files and `CITATION.cff`. Set the `hlm-ng` dependency
   in `hlm-models` to the supported range, for example `hlm-ng>=0.1.0,<0.2`.
   Update the release status and installation command in the README.
   Run `uv lock` and commit the lockfile with the version changes.
2. Wait for a green CI run on that commit. Build and check the
   [Docker image](docker/README.md) locally if releasing it.
3. Publish a GitHub release from that commit with tag `vX.Y.Z`.
   The workflow retests the tagged code, checks the tag against the installed
   wheels and citation, and passes the tested files to PyPI. The optional
   Docker job builds and checks both examples before pushing the image.
4. Check both PyPI project pages, verify the Zenodo record and save the
   version DOI for citations. If published, record the Docker image digest.
   These services publish independently. If one fails, check what reached
   each service before retrying a failed job.
