// @vitest-environment jsdom
// Entity: Agent Builder
// Relationship: Verifies CodeForest and the existing graph occupy separate workspace surfaces.
import {render,screen} from '@testing-library/react';
import {expect,it} from 'vitest';
import CompanionSurfaceHost from './CompanionSurfaceHost';

it('opens CodeForest in its own companion surface',()=>{
  const surfaces={
    knowledgeSurface:<div>Knowledge graph</div>,
    tradingSurface:<div>Trading</div>,
    codeForestSurface:<div>CodeForest canvas</div>,
  };
  const view=render(<CompanionSurfaceHost {...surfaces} workspaceView="codeforest"/>);
  expect(screen.getByText('CodeForest canvas')).toBeTruthy();
  expect(screen.queryByText('Knowledge graph')).toBeNull();
  view.rerender(<CompanionSurfaceHost {...surfaces} workspaceView="knowledge"/>);
  expect(screen.getByText('Knowledge graph')).toBeTruthy();
  expect(screen.queryByText('CodeForest canvas')).toBeNull();
});
