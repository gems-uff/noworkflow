# Making a new release of noworkflow_labextension

The extension can be published to `PyPI` and `npm` manually or using the [Jupyter Releaser](https://github.com/jupyter-server/jupyter_releaser).

## Manual release

### Python package

This extension can be distributed as Python packages. All of the Python
packaging instructions are in the `pyproject.toml` file to wrap your extension in a
Python package. Before generating a package, you first need to install some tools:

```bash
pip install build twine hatch
```

Bump the version using `hatch`, which writes it to `package.json` (the package takes its version from there).
See the docs on [hatch-nodejs-version](https://github.com/agoose77/hatch-nodejs-version#semver) for details.

```bash
hatch version <new-version>
```

The workspace's `package-lock.json` (in `src/frontend`) repeats the version under `packages/labextension`: change it there too, in the same commit.

Build the package from the production build of the extension. `python -m build` packs whatever `noworkflow_labextension/labextension` already holds (`skip-if-exists` in `pyproject.toml`), and the workspace's `npm run build` leaves a development build there, unminified and with source maps. So, from `src/frontend`:

```bash
npm ci
cd packages/labextension
npm run build:prod
python -m build
```

`build:prod` builds the shared packages the extension imports, then the extension, minified and without source maps. `python -m build` creates the source package (`.tar.gz`) and the binary package (`.whl`) in `dist/`. Check that the wheel carries no source map:

```bash
unzip -l dist/*.whl | grep -c '\.map$'
```

It must print `0`.

> `python setup.py sdist bdist_wheel` is deprecated and will not work for this package.

Then to upload the package to PyPI, do:

```bash
twine upload dist/*
```

Tag the commit the package was built from with an annotated tag named `labextension-<version>`. The extension shares this repository with noWorkflow, whose tags are the bare version (`2.2.3`), so its tags carry the package's name as a prefix:

```bash
git tag -a labextension-<version> -m "noworkflow_labextension <version>" <commit>
git push origin labextension-<version>
```

### NPM package

To publish the frontend part of the extension as a NPM package, do:

```bash
npm login
npm publish --access public
```
