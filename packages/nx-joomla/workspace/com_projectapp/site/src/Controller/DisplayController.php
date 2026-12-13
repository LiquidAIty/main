<?php
namespace Workspace\Component\Projectapp\Site\Controller;

use Joomla\CMS\MVC\Controller\BaseController;

defined('_JEXEC') or die;

final class DisplayController extends BaseController
{
    public function display($cachable = false, $urlparams = [])
    {
        if ($this->input->getCmd('view') === 'workspace') {
            $document = $this->app->getDocument();
            if ($document->getType() !== 'html' || $this->input->exists('template')
                || $this->input->exists('templateStyle') || $this->input->exists('tmpl')) {
                throw new \RuntimeException('Workspace unavailable.', 404);
            }
            $this->app->allowCache(false);
            $this->app->setHeader('Cache-Control', 'private, no-store', true);
            $this->app->setHeader('X-Content-Type-Options', 'nosniff', true);
            $this->app->setTemplate('workspacepaper');
            $document->setTitle('LiquidAIty');
            $assets = $document->getWebAssetManager();
            $assets->useStyle('com_projectapp.cesium')->useStyle('com_projectapp.workspace')
                ->useScript('com_projectapp.workspace');
            require JPATH_COMPONENT . '/tmpl/workspace/default.php';
            return $this;
        }
        $item = $this->app->getMenu()->getActive();
        $document = $this->app->getDocument();
        // SiteMenu loads published items only. Its getItems filter applies user access and language.
        if (!$item || $item->type !== 'component' || !$this->app->getMenu()->getItems('id', $item->id, true)
            || $this->input->getInt('Itemid') !== (int) $item->id
            || ($item->query['option'] ?? '') !== 'com_projectapp' || ($item->query['view'] ?? '') !== 'app'
            || $this->input->getCmd('view') !== 'app' || !in_array($document->getType(), ['html', 'json'], true)
            || $this->input->exists('template') || $this->input->exists('templateStyle')
            || !$item->getParams()->get('menu_show', 1)
            || !in_array((int) $item->access, $this->app->getIdentity()->getAuthorisedViewLevels())
            || ($item->language !== '*' && $item->language !== $this->app->getLanguage()->getTag())) {
            throw new \RuntimeException('Project application unavailable.', 404);
        }

        $style = $this->app->getTemplate(true)->params;
        $projectId = (string) $style->get('project_id');
        $origin = (string) $style->get('dashboard_origin');
        $workspace = (string) $item->getParams()->get('workspace');
        $cardId = (string) $item->getParams()->get('card_id');
        $menuId = (int) $item->id;
        $title = (string) $item->title;
        if (!preg_match('/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/iD', $projectId)
            || !preg_match('/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/D', $cardId)
            || !in_array($workspace, ['analyst', 'trading', 'quant', 'hedger', 'worldview', 'knowledge', 'designer', 'nrgsim'], true)
            || !preg_match('~^(?:https://[a-zA-Z0-9.-]+|http://127\.0\.0\.1)(?::[1-9][0-9]{0,4})?/?$~D', $origin)
            || !filter_var($origin, FILTER_VALIDATE_URL)) {
            throw new \RuntimeException('Project application binding unavailable.', 404);
        }

        $origin = rtrim($origin, '/');
        $href = $origin . '/agentbuilder?' . http_build_query(compact('projectId', 'workspace', 'cardId'));
        $binding = compact('projectId', 'menuId', 'title', 'workspace', 'cardId', 'href');
        $this->app->allowCache(false);
        $this->app->setHeader('Cache-Control', 'private, no-store', true);
        if ($document->getType() === 'json') {
            $this->app->setHeader('Vary', 'Origin', false);
            if ((int) $item->access === 1 && $this->app->getIdentity()->guest && ($_SERVER['HTTP_ORIGIN'] ?? '') === $origin) {
                $this->app->setHeader('Access-Control-Allow-Origin', $origin, true);
            }
            echo json_encode($binding, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES);
        } else {
            $document->getWebAssetManager()->useStyle('com_projectapp.page');
            require JPATH_COMPONENT . '/tmpl/app/default.php';
        }
        return $this;
    }
}
