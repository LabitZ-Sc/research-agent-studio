import os
import tempfile

# Must run before importing any app modules, regardless of test file order.
os.environ['SCHOLAR_DATA_DIR']=tempfile.mkdtemp(prefix='research-isolated-tests-')
os.environ['SCHOLAR_TEST_ROOT']=os.environ['SCHOLAR_DATA_DIR']
os.environ.pop('SCHOLAR_API_KEY',None)

os.environ.pop('SCHOLAR_OFFLINE',None)
