"""A reproducible twenty-PDF citation collection, with a star plus a chain."""
from pathlib import Path


def create_collection(folder,count=20):
    from reportlab.pdfgen.canvas import Canvas
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True);paths=[]
    for i in range(count):
        path=folder/f'2401.{10000+i}v1.pdf';title=f'Network Paper {i:02d} Methods and Evidence'
        c=Canvas(str(path),pagesize=(600,800));c.setTitle(title);c.setFont('Helvetica',11)
        lines=[title,'Abstract','We study graph reasoning with controlled experiments on Dataset A.',
            'The measured results require careful replication and do not prove universal superiority.',
            'Introduction mentions Network Paper 19 Methods and Evidence outside references.',
            'Future Work','We plan calibration experiments and robust graph reasoning on Dataset B.',
            'Limitations include a restricted sample and missing external evidence.','References']
        targets=sorted(set(([0] if i else [])+([i-1] if i>1 else [])))
        for target in targets:lines.append(f'Network Paper {target:02d} Methods and Evidence. arXiv:2401.{10000+target}.')
        if not targets:lines.append('An external paper. arXiv:2301.99999.')
        for row,line in enumerate(lines):c.drawString(24,760-row*25,line)
        c.save();paths.append(str(path))
    return paths
