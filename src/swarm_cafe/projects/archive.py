"""What goes when a project is archived, and when it's deleted. All of it can be done again after a crash.

The remote is never touched, neither here nor there.
"""

from contextlib import suppress
from pathlib import Path

from swarm_cafe.home import ProjectHome, remove_folder
from swarm_cafe.repo.settings_repository import SettingsRepository
from swarm_cafe.runner.containers import Containers
from swarm_cafe.runner.gates import forget_holders
from swarm_cafe.runner.talk import Ending

ARCHIVED = Ending("interrupted", "the project was archived", "halted")


def tidy(project: ProjectHome, containers: Containers) -> None:
    """What an archived project doesn't need, and can have again: its containers, images and package folders. Raises
    `ContainersFailed` and `OSError`."""
    containers.clean()
    containers.remove_images()
    imports = project.importing  # its own copies stay, and which repositories the project gets
    of_import = (imports.worktrees, imports.owners, imports.ci_worktree, imports.caches, imports.ci_caches)
    for folder in (
        project.caches,
        project.ci_caches,
        project.agents,
        *of_import,
        imports.agents,
        imports.halted,
        imports.leftover,
    ):
        _remove(folder)


def delete(project: ProjectHome, containers: Containers, settings: SettingsRepository) -> None:
    """Everything that is here of it. Raises what `tidy` does, and `GitFailed`."""
    containers.clean()
    containers.remove_images()
    forget_holders(project)
    for folder in (there for there in project.of.folder.iterdir() if there.is_symlink()):
        if (folder.parent / folder.readlink()).is_relative_to(project.folder):  # a namespace from before has these
            folder.unlink()
    _remove(project.importing.folder)
    _remove(project.importing.leftover)
    _remove(project.folder)
    settings.remove(project.name, f"The project {project.name} is deleted")


def _remove(folder: Path) -> None:
    if folder.is_symlink():
        raise OSError(f"{folder} is a link, and what it leads to is left alone. Remove the link yourself")
    with suppress(FileNotFoundError):
        remove_folder(folder)
