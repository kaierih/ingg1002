from os import getenv

from traitlets import Dict, Unicode, Bool, observe
from traitlets.config.loader import Config
from textwrap import dedent
from base64 import b64encode
from nbgrader import utils
from nbgrader.preprocessors import NbGraderPreprocessor
from typing import Any, Tuple
from nbformat.notebooknode import NotebookNode
from nbconvert.exporters.exporter import ResourcesDict

# Answer cell prompts
#c.CourseDirectory.db_url = getenv("NBGRADER_DB_URL")
c.ClearSolutions.code_stub = {'python': '#-------------------------------------\n# SKRIV DIN KODE HER!\n#-------------------------------------', 'matlab': "% YOUR CODE HERE\nerror('No Answer Given!')", 'octave': "% YOUR CODE HERE\nerror('No Answer Given!')", 'java': '// YOUR CODE HERE'}
c.ClearSolutions.text_stub = 'SKRIV TEORIBESVARELSE HER:'

hidden_test_tag = "autofeedback"
plot_tag = "plot_task"

# Prepocessor shenanigans


class NoCellsDeletable(NbGraderPreprocessor):
    """A preprocessor to tag every cell in the assignment as "deletable": false"""
    
    def preprocess_cell(self,
                        cell: NotebookNode,
                        resources: ResourcesDict,
                        cell_index: int
                        ) -> Tuple[NotebookNode, ResourcesDict]:
        
        cell['metadata']['deletable'] = False
            
        return cell, resources

class LockMarkdownCells(NbGraderPreprocessor):
    """A preprocessor to make every mardkown cell read-only"""
    def preprocess_cell(self, 
                        cell: NotebookNode,
                        resources: ResourcesDict,
                        cell_index: int
                        ) -> Tuple[NotebookNode, ResourcesDict]:
        
        if cell.cell_type == 'markdown':
            cell['metadata']['editable'] = False
            
        return cell, resources

class TagPlotCells(NbGraderPreprocessor):
    """A preprocessor for identifying solution cells with plot outputs and tagging them"""

    def preprocess_cell(self,
                        cell: NotebookNode,
                        resources: ResourcesDict,
                        cell_index: int
                        ) -> Tuple[NotebookNode, ResourcesDict]:
        if utils.is_solution(cell):
            for output in cell['outputs']:
                if output['output_type'] == 'display_data' and hasattr(output['data'], 'image/png'):
                    if hidden_test_tag in cell['metadata'].keys():
                        cell['metadata'][hidden_test_tag][plot_tag] = True
                    else:
                        cell['metadata'][hidden_test_tag] = {plot_tag: True}
        return cell, resources

class PreservePlots(NbGraderPreprocessor):
    """A preprocessor for making sure a plot object created by a plotting task is available in variable 'fig'."""
    def preprocess_cell(self,
                        cell: NotebookNode,
                        resources: ResourcesDict,
                        cell_index: int
                        ) -> Tuple[NotebookNode, ResourcesDict]:
        if utils.is_solution(cell):
            if cell['metadata'].get(hidden_test_tag, False) and cell['metadata'][hidden_test_tag].get(plot_tag, False):
                lines = cell.source.split("\n")
                new_lines = []

                # Remove any calls to plt.show()
                for line in lines:
                    if ".show(" not in line:
                        new_lines.append(line)

                # Make sure gcf() is available
                new_lines.insert(0, "from matplotlib.pyplot import gcf")

                # Add active figure to variable "fig"
                new_lines.append("fig = gcf()")

                cell.source = "\n".join(new_lines)

        return cell, resources

class ObfuscateHiddenTests(NbGraderPreprocessor):

    begin_test_delimeter = Unicode(
        "BEGIN HIDDEN TESTS",
        help="The delimiter marking the beginning of hidden tests cases"
    ).tag(config=True)

    end_test_delimeter = Unicode(
        "END HIDDEN TESTS",
        help="The delimiter marking the end of hidden tests cases"
    ).tag(config=True)

    enforce_metadata = Bool(
        True,
        help=dedent(
            """
            Whether or not to complain if cells containing hidden test regions
            are not marked as grade cells. WARNING: this will potentially cause
            things to break if you are using the full nbgrader pipeline. ONLY
            disable this option if you are only ever planning to use nbgrader
            assign.
            """
        )
    ).tag(config=True)

    def _remove_hidden_test_region(self, cell: NotebookNode) -> bool:
        """Find a region in the cell that is delimeted by
        `self.begin_test_delimeter` and `self.end_test_delimeter` (e.g.  ###
        BEGIN HIDDEN TESTS and ### END HIDDEN TESTS). Remove that region
        depending the cell type.

        This modifies the cell in place, and then returns True if a
        hidden test region was removed, and False otherwise.
        """
        # pull out the cell input/source
        lines = cell.source.split("\n")

        new_lines = []
        test_lines = []
        in_test = False
        removed_test = False

        for line in lines:
            # begin the test area
            if self.begin_test_delimeter in line:

                # check to make sure this isn't a nested BEGIN HIDDEN TESTS
                # region
                if in_test:
                    raise RuntimeError(
                        "Encountered nested begin hidden tests statements")
                in_test = True
                removed_test = True

            # end the solution area
            elif self.end_test_delimeter in line:
                in_test = False

            # add lines as long as it's not in the hidden tests region
            elif in_test:
                test_lines.append(line)
            elif not in_test:
                new_lines.append(line)

        # we finished going through all the lines, but didn't find a
        # matching END HIDDEN TESTS statment
        if in_test:
            raise RuntimeError("No end hidden tests statement found")

        # replace the cell source
        cell.source = "\n".join(new_lines)

        if removed_test:
            test_string = "\n".join(test_lines)
            test_string_encoded = b64encode(bytes(test_string, 'utf8')).decode('utf-8')
            cell.metadata[hidden_test_tag] = {'test_code': test_string_encoded}

        return removed_test

    def preprocess(self, nb: NotebookNode, resources: ResourcesDict) -> Tuple[NotebookNode, ResourcesDict]:
        nb, resources = super(ObfuscateHiddenTests, self).preprocess(nb, resources)
        if 'celltoolbar' in nb.metadata:
            del nb.metadata['celltoolbar']
        return nb, resources

    def preprocess_cell(self,
                        cell: NotebookNode,
                        resources: ResourcesDict,
                        cell_index: int
                        ) -> Tuple[NotebookNode, ResourcesDict]:
        # remove hidden test regions
        removed_test = self._remove_hidden_test_region(cell)

        # determine whether the cell is a grade cell
        is_grade = utils.is_grade(cell)

        # check that it is marked as a grade cell if we remove a test
        # region -- if it's not, then this is a problem, because the cell needs
        # to be given an id
        if not is_grade and removed_test:
            if self.enforce_metadata:
                raise RuntimeError(
                    "Hidden test region detected in a non-grade cell; "
                    "please make sure all solution regions are within "
                    "'Autograder tests' cells."
                )

        return cell, resources

# LimitOutput is run by default during autograding. 
c.LimitOutput.enabled = True
c.LimitOutput.max_traceback = 3 # Smaller values won't work.

c.GenerateAssignment.preprocessors = [
        'nbgrader.preprocessors.IncludeHeaderFooter',
        'nbgrader.preprocessors.InstantiateTests',
        'nbgrader.preprocessors.LockCells',
        NoCellsDeletable,
        'nbgrader.preprocessors.Execute',
        TagPlotCells,
        'nbgrader.preprocessors.ClearSolutions',
        'nbgrader.preprocessors.ClearOutput',
        'nbgrader.preprocessors.CheckCellMetadata',
        'nbgrader.preprocessors.ComputeChecksums',
        'nbgrader.preprocessors.SaveCells',
        ObfuscateHiddenTests,
        'nbgrader.preprocessors.ClearHiddenTests',
        'nbgrader.preprocessors.ClearMarkScheme',
        'nbgrader.preprocessors.ComputeChecksums',
        'nbgrader.preprocessors.CheckCellMetadata'
]

c.GenerateFeedback.preprocessors = [
    'nbgrader.preprocessors.GetGrades',
    'nbconvert.preprocessors.CSSHTMLHeaderPreprocessor',
    'nbgrader.preprocessors.ClearHiddenTests',
    'nbgrader.preprocessors.LimitOutput'
]

c.Autograde.sanitize_preprocessors.append(PreservePlots)